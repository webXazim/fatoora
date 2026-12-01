use std::env;

use jsonwebtoken::{decode, Algorithm, DecodingKey, Validation};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sqlx::{FromRow, PgPool};
use thiserror::Error;
use uuid::Uuid;

#[derive(Debug, Clone)]
pub struct JwtConfig {
    pub verifying_key: String,
    pub issuer: String,
    pub audience: Option<String>,
    pub require_active_session: bool,
}

impl JwtConfig {
    /// Build a verifier-only configuration for the Rust runtime.
    ///
    /// The Axum runtime is verifier-only and accepts RS256 only. It receives
    /// the public verification key, never Django's private signing key.
    pub fn from_env() -> Result<Self, AuthConfigError> {
        let algorithm = env::var("JWT_ALGORITHM").unwrap_or_else(|_| "RS256".into());
        if !algorithm.trim().eq_ignore_ascii_case("RS256") {
            return Err(AuthConfigError::VerifierRequiresRs256(algorithm));
        }

        let verifying_key = read_public_key()?;
        let issuer = env::var("JWT_ISSUER").unwrap_or_else(|_| "docgen".into());
        let audience = env::var("JWT_AUDIENCE")
            .ok()
            .map(|value| value.trim().to_owned())
            .filter(|value| !value.is_empty());
        let require_active_session = parse_bool_env("RUST_AUTH_REQUIRE_ACTIVE_SESSION", true)?;
        if !require_active_session {
            return Err(AuthConfigError::InvalidBoolean {
                key: "RUST_AUTH_REQUIRE_ACTIVE_SESSION",
                value: "false (session revocation must remain enabled)".into(),
            });
        }

        Ok(Self {
            verifying_key,
            issuer,
            audience,
            require_active_session,
        })
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Claims {
    pub exp: usize,
    #[serde(default)]
    pub iat: Option<usize>,
    #[serde(default)]
    pub jti: Option<String>,
    #[serde(default)]
    pub token_type: Option<String>,
    #[serde(default)]
    pub user_id: Value,
    #[serde(default)]
    pub sid: Option<String>,
    #[serde(default)]
    pub hash_password: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Principal {
    pub user_id: i64,
    pub username: String,
    pub is_staff: bool,
    pub is_superuser: bool,
    pub session_id: Option<String>,
}


#[derive(Debug, Clone, Serialize, Default)]
pub struct BillingAccess {
    pub has_general_access: bool,
    pub has_zatca_access: bool,
}

#[derive(Debug, Clone, Serialize, FromRow)]
pub struct BusinessContext {
    pub business_id: String,
    pub slug: String,
    pub name: String,
    pub role: String,
}

#[derive(Debug, Clone, Serialize, FromRow)]
pub struct ModuleScopeGrant {
    pub scope_kind: String,
    pub scope_target_id: String,
    pub scope_label: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct ModuleAccessContext {
    pub business: BusinessContext,
    pub module: String,
    pub membership_id: Option<String>,
    pub role_id: String,
    pub permission_mode: String,
    pub permissions: Vec<String>,
    pub scopes: Vec<ModuleScopeGrant>,
    pub broad_scope: bool,
}

impl ModuleAccessContext {
    pub fn has_permission(&self, permission: &str) -> bool {
        self.permissions.iter().any(|candidate| candidate == permission)
    }
}

pub struct JwtVerifier {
    key: DecodingKey,
    validation: Validation,
    require_active_session: bool,
}

#[derive(Debug, Error)]
pub enum AuthConfigError {
    #[error("JWT verification requires RS256; configured JWT_ALGORITHM was {0:?}")]
    VerifierRequiresRs256(String),
    #[error("JWT_VERIFYING_KEY_B64 is required")]
    MissingVerifyingKey,
    #[error("JWT_VERIFYING_KEY_B64 is not valid base64: {0}")]
    InvalidBase64(#[source] base64::DecodeError),
    #[error("JWT_VERIFYING_KEY_B64 must decode to UTF-8 PEM: {0}")]
    InvalidUtf8(#[source] std::string::FromUtf8Error),
    #[error("invalid RSA verifying key: {0}")]
    InvalidRsaKey(#[source] jsonwebtoken::errors::Error),
    #[error("invalid boolean environment variable {key}: {value:?}")]
    InvalidBoolean { key: &'static str, value: String },
}

#[derive(Debug, Error)]
pub enum AuthError {
    #[error("authorization header is missing")]
    MissingAuthorization,
    #[error("authorization header is malformed")]
    InvalidAuthorization,
    #[error("access token is invalid: {0}")]
    InvalidToken(#[source] jsonwebtoken::errors::Error),
    #[error("refresh or non-access JWTs cannot authenticate API requests")]
    WrongTokenType,
    #[error("JWT user_id claim is missing or invalid")]
    InvalidUserId,
    #[error("JWT sid claim is required for this runtime")]
    MissingSession,
    #[error("account is inactive or no longer exists")]
    InactiveUser,
    #[error("email verification is required")]
    UnverifiedUser,
    #[error("credentials changed; sign in again")]
    CredentialsChanged,
    #[error("session is revoked, ended, missing, or does not belong to the authenticated user")]
    InactiveSession,
    #[error("authentication database lookup failed: {0}")]
    Database(#[source] sqlx::Error),
}

#[derive(Debug, Error)]
pub enum BusinessError {
    #[error("selected business id is invalid")]
    InvalidSelection,
    #[error("selected business was not found, is inactive, or does not belong to this user")]
    BusinessNotOwned,
    #[error("no active business account exists for this user")]
    NoActiveBusiness,
    #[error("multiple active businesses exist; X-Business-ID is required")]
    SelectionRequired,
    #[error("the selected business does not grant access to the requested module")]
    ModuleAccessDenied,
    #[error("the selected business does not have an effective Billing entitlement for the requested module")]
    ModuleEntitlementRequired,
    #[error("business database lookup failed: {0}")]
    Database(#[source] sqlx::Error),
}

#[derive(Debug, FromRow)]
struct UserRow {
    id: i64,
    username: String,
    is_active: bool,
    is_staff: bool,
    is_superuser: bool,
    is_email_verified: bool,
    two_factor_enabled: bool,
    password_fingerprint: String,
}

#[derive(Debug, FromRow)]
struct BusinessRow {
    id: String,
    slug: String,
    name: String,
}

#[derive(Debug, FromRow)]
struct ModuleBusinessRow {
    id: String,
    slug: String,
    name: String,
    membership_id: Option<String>,
    role_id: Option<String>,
    permission_mode: Option<String>,
    is_owner: bool,
}

impl JwtVerifier {
    pub fn new(config: &JwtConfig) -> Result<Self, AuthConfigError> {
        let pem = normalize_pem(&config.verifying_key);
        let key = DecodingKey::from_rsa_pem(pem.as_bytes()).map_err(AuthConfigError::InvalidRsaKey)?;
        let mut validation = Validation::new(Algorithm::RS256);
        validation.set_issuer(&[config.issuer.as_str()]);
        if let Some(audience) = config.audience.as_deref() {
            validation.set_audience(&[audience]);
        }
        validation.validate_exp = true;

        Ok(Self {
            key,
            validation,
            require_active_session: config.require_active_session,
        })
    }

    pub async fn authenticate(&self, pool: &PgPool, authorization: Option<&str>) -> Result<Principal, AuthError> {
        let token = bearer_token(authorization)?;
        let data = decode::<Claims>(token, &self.key, &self.validation).map_err(AuthError::InvalidToken)?;
        let claims = data.claims;

        if claims.token_type.as_deref() != Some("access") {
            return Err(AuthError::WrongTokenType);
        }
        let user_id = value_to_i64(&claims.user_id).ok_or(AuthError::InvalidUserId)?;

        let user = sqlx::query_as::<_, UserRow>(
            r#"
            SELECT id, username, is_active, is_staff, is_superuser,
                   is_email_verified,
                   (two_factor_enabled OR EXISTS(SELECT 1 FROM accounts_accountauthenticator factor WHERE factor.user_id=accounts_user.id AND factor.enabled_at IS NOT NULL)) AS two_factor_enabled,
                   upper(md5(password)) AS password_fingerprint
            FROM accounts_user
            WHERE id = $1
            "#,
        )
        .bind(user_id)
        .fetch_optional(pool)
        .await
        .map_err(AuthError::Database)?
        .ok_or(AuthError::InactiveUser)?;

        if !user.is_active {
            return Err(AuthError::InactiveUser);
        }
        if !user.is_email_verified {
            return Err(AuthError::UnverifiedUser);
        }
        if claims.hash_password.as_deref() != Some(user.password_fingerprint.as_str()) {
            return Err(AuthError::CredentialsChanged);
        }

        if self.require_active_session || user.two_factor_enabled {
            let sid = claims.sid.as_deref().filter(|value| !value.trim().is_empty()).ok_or(AuthError::MissingSession)?;
            let sid = Uuid::parse_str(sid).map_err(|_| AuthError::InactiveSession)?;
            let active = sqlx::query_scalar::<_, bool>(
                r#"
                SELECT EXISTS (
                    SELECT 1
                    FROM accounts_accountsession
                    WHERE user_id = $1
                      AND session_id = $2::uuid
                      AND revoked_at IS NULL
                      AND ended_at IS NULL
                      AND created_at > NOW() - interval '7 days'
                      AND (NOT $3 OR metadata->>'mfa_verified' = 'true')
                )
                "#,
            )
            .bind(user_id)
            .bind(sid)
            .bind(user.two_factor_enabled)
            .fetch_one(pool)
            .await
            .map_err(AuthError::Database)?;
            if !active {
                return Err(AuthError::InactiveSession);
            }
        }

        Ok(Principal {
            user_id: user.id,
            username: user.username,
            is_staff: user.is_staff,
            is_superuser: user.is_superuser,
            session_id: claims.sid,
        })
    }
}

async fn resolve_assignment_billing_access(
    pool: &PgPool,
    business: &BusinessContext,
) -> Result<Option<BillingAccess>, sqlx::Error> {
    #[derive(Debug, FromRow)]
    struct AssignmentAccessRow {
        has_general_access: bool,
        has_zatca_access: bool,
    }

    let row = sqlx::query_as::<_, AssignmentAccessRow>(
        r#"
        WITH commercial AS (
            SELECT account.id AS account_id
            FROM documents_businessaccount business
            LEFT JOIN billing_billingaccount account
              ON account.owner_id = business.owner_id
             AND account.status = 'active'
            WHERE business.id = $1::uuid
              AND business.is_active = TRUE
            LIMIT 1
        ),
        effective_subscription AS (
            SELECT subscription.id
            FROM billing_billingaccountsubscription subscription
            JOIN commercial ON commercial.account_id = subscription.billing_account_id
            WHERE CASE
                    WHEN subscription.status IN ('active', 'cancel-scheduled') THEN
                        (subscription.current_period_end IS NULL OR subscription.current_period_end > NOW())
                        AND (subscription.cancellation_effective_at IS NULL OR subscription.cancellation_effective_at > NOW())
                    WHEN subscription.status = 'trialing' THEN
                        (subscription.current_period_end IS NULL OR subscription.current_period_end > NOW())
                        AND (subscription.trial_end IS NULL OR subscription.trial_end > NOW())
                    WHEN subscription.status IN ('payment-pending', 'past-due', 'grace') THEN
                        COALESCE(subscription.grace_until, subscription.current_period_end) > NOW()
                    ELSE FALSE
                  END
            ORDER BY subscription.updated_at DESC, subscription.created_at DESC
            LIMIT 1
        ),
        effective_products AS (
            SELECT DISTINCT product.code
            FROM effective_subscription subscription
            JOIN billing_billingsubscriptionproduct subscription_product
              ON subscription_product.subscription_id = subscription.id
            JOIN billing_billingproduct product
              ON product.id = subscription_product.product_id
             AND product.is_active = TRUE
            JOIN billing_billingbusinessproductassignment assignment
              ON assignment.subscription_product_id = subscription_product.id
             AND assignment.business_id = $1::uuid
            WHERE (
                    subscription_product.status = 'active'
                    OR (
                        subscription_product.status = 'scheduled-removal'
                        AND subscription_product.removal_effective_at > NOW()
                    )
                  )
              AND (
                    assignment.status = 'active'
                    OR (
                        assignment.status = 'scheduled-removal'
                        AND assignment.removal_effective_at > NOW()
                    )
                  )
        )
        SELECT
            EXISTS(SELECT 1 FROM effective_products WHERE code = 'documents') AS has_general_access,
            EXISTS(SELECT 1 FROM effective_products WHERE code = 'zatca') AS has_zatca_access
        FROM commercial
        "#,
    )
    .bind(&business.business_id)
    .fetch_optional(pool)
    .await?;

    Ok(row.map(|row| BillingAccess {
        has_general_access: row.has_general_access,
        has_zatca_access: row.has_zatca_access,
    }))
}

pub async fn resolve_billing_access(
    pool: &PgPool,
    _principal: &Principal,
    business: &BusinessContext,
) -> Result<BillingAccess, sqlx::Error> {
    // Final Billing freeze: generic subscription-product/business assignments are the
    // only commercial authority. Retained legacy subscription rows never grant access.
    Ok(resolve_assignment_billing_access(pool, business).await?.unwrap_or_default())
}

pub async fn resolve_billing_read_access(pool: &PgPool, principal: &Principal, business: &BusinessContext) -> Result<BillingAccess, BusinessError> {
    let mut access = resolve_billing_access(pool, principal, business).await.map_err(BusinessError::Database)?;
    access.has_general_access |= business_module_retained_read_access(pool, &business.business_id, "documents").await?;
    access.has_zatca_access |= business_module_retained_read_access(pool, &business.business_id, "zatca").await?;
    Ok(access)
}

pub async fn principal_has_platform_tenant_access(
    pool: &PgPool,
    principal: &Principal,
) -> Result<bool, sqlx::Error> {
    if principal.is_superuser {
        return Ok(true);
    }
    if !principal.is_staff {
        return Ok(false);
    }
    sqlx::query_scalar::<_, bool>(
        r#"SELECT EXISTS(
          SELECT 1
          FROM accounts_user_user_permissions up
          JOIN auth_permission p ON p.id=up.permission_id
          JOIN django_content_type ct ON ct.id=p.content_type_id
          WHERE up.user_id=$1
            AND p.codename='platform_tenant_access'
            AND ct.app_label='business_access'
          UNION ALL
          SELECT 1
          FROM accounts_user_groups ug
          JOIN auth_group_permissions gp ON gp.group_id=ug.group_id
          JOIN auth_permission p ON p.id=gp.permission_id
          JOIN django_content_type ct ON ct.id=p.content_type_id
          WHERE ug.user_id=$1
            AND p.codename='platform_tenant_access'
            AND ct.app_label='business_access'
        )"#,
    )
    .bind(principal.user_id)
    .fetch_one(pool)
    .await
}

async fn audit_platform_tenant_access(
    pool: &PgPool,
    principal: &Principal,
    business_id: &str,
    module: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        r#"INSERT INTO audits_auditevent(
          id,created_at,updated_at,actor_id,action,target_type,target_id,payload,request_id,ip_address,user_agent
        ) VALUES (
          $1,NOW(),NOW(),$2,'security.platform_tenant_access','BusinessAccount',$3,
          jsonb_build_object('business_id',$3,'module',$4,'source','rust.auth.resolve_module_access'),'',NULL,''
        )"#,
    )
    .bind(Uuid::new_v4())
    .bind(principal.user_id)
    .bind(business_id)
    .bind(module)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn resolve_business(
    pool: &PgPool,
    principal: &Principal,
    selected_business_id: Option<&str>,
) -> Result<BusinessContext, BusinessError> {
    if let Some(selected) = selected_business_id.map(str::trim).filter(|value| !value.is_empty()) {
        let row = sqlx::query_as::<_, BusinessRow>(
            r#"
            SELECT id::text AS id, slug, name
            FROM documents_businessaccount
            WHERE id = $1::uuid
              AND owner_id = $2
              AND is_active = TRUE
            "#,
        )
        .bind(selected)
        .bind(principal.user_id)
        .fetch_optional(pool)
        .await
        .map_err(|error| match database_invalid_uuid(&error) {
            true => BusinessError::InvalidSelection,
            false => BusinessError::Database(error),
        })?
        .ok_or(BusinessError::BusinessNotOwned)?;
        return Ok(to_business_context(row));
    }

    let rows = sqlx::query_as::<_, BusinessRow>(
        r#"
        SELECT id::text AS id, slug, name
        FROM documents_businessaccount
        WHERE owner_id = $1
          AND is_active = TRUE
        ORDER BY name, created_at, id
        LIMIT 2
        "#,
    )
    .bind(principal.user_id)
    .fetch_all(pool)
    .await
    .map_err(BusinessError::Database)?;

    match rows.len() {
        0 => Err(BusinessError::NoActiveBusiness),
        1 => Ok(to_business_context(rows.into_iter().next().expect("length checked"))),
        _ => Err(BusinessError::SelectionRequired),
    }
}

const BILLING_GATED_MODULES: [&str; 5] = ["documents", "zatca", "inventory", "payroll", "accounting"];

pub async fn business_module_commercially_entitled(
    pool: &PgPool,
    business_id: &str,
    module: &str,
) -> Result<bool, BusinessError> {
    if !BILLING_GATED_MODULES.contains(&module) {
        return Ok(true);
    }
    let entitled = sqlx::query_scalar::<_, bool>(
        r#"
        SELECT EXISTS (
            SELECT 1
            FROM documents_businessaccount business
            JOIN billing_billingaccount account
              ON account.owner_id = business.owner_id
             AND account.status = 'active'
            JOIN billing_billingaccountsubscription subscription
              ON subscription.billing_account_id = account.id
            JOIN billing_billingsubscriptionproduct subscription_product
              ON subscription_product.subscription_id = subscription.id
            JOIN billing_billingproduct product
              ON product.id = subscription_product.product_id
             AND product.is_active = TRUE
             AND product.code = $2
            JOIN billing_billingbusinessproductassignment assignment
              ON assignment.subscription_product_id = subscription_product.id
             AND assignment.business_id = business.id
            WHERE business.id = $1::uuid
              AND business.is_active = TRUE
              AND CASE
                    WHEN subscription.status IN ('active', 'cancel-scheduled') THEN
                        (subscription.current_period_end IS NULL OR subscription.current_period_end > NOW())
                        AND (subscription.cancellation_effective_at IS NULL OR subscription.cancellation_effective_at > NOW())
                    WHEN subscription.status = 'trialing' THEN
                        (subscription.current_period_end IS NULL OR subscription.current_period_end > NOW())
                        AND (subscription.trial_end IS NULL OR subscription.trial_end > NOW())
                    WHEN subscription.status IN ('payment-pending', 'past-due', 'grace') THEN
                        COALESCE(subscription.grace_until, subscription.current_period_end) > NOW()
                    ELSE FALSE
                  END
              AND (
                    subscription_product.status = 'active'
                    OR (
                        subscription_product.status = 'scheduled-removal'
                        AND subscription_product.removal_effective_at > NOW()
                    )
                  )
              AND (
                    assignment.status = 'active'
                    OR (
                        assignment.status = 'scheduled-removal'
                        AND assignment.removal_effective_at > NOW()
                    )
                  )
        )
        "#,
    )
    .bind(business_id)
    .bind(module)
    .fetch_one(pool)
    .await
    .map_err(BusinessError::Database)?;
    Ok(entitled)
}

/// Commercial expiry preserves historical reads, not write permission or tenant authority.
pub async fn business_module_retained_read_access(pool: &PgPool, business_id: &str, module: &str) -> Result<bool, BusinessError> {
    sqlx::query_scalar::<_, bool>(r#"
        SELECT EXISTS (
            SELECT 1 FROM documents_businessaccount b
            JOIN billing_billingaccount a ON a.owner_id=b.owner_id AND a.status='active'
            JOIN billing_billingaccountsubscription s ON s.billing_account_id=a.id
            JOIN billing_billingsubscriptionproduct sp ON sp.subscription_id=s.id
            JOIN billing_billingproduct p ON p.id=sp.product_id AND p.is_active=TRUE AND p.code=$2
            JOIN billing_billingbusinessproductassignment ba ON ba.subscription_product_id=sp.id AND ba.business_id=b.id
            WHERE b.id=$1::uuid AND b.is_active=TRUE
              AND s.status IN ('trialing','active','payment-pending','past-due','grace','cancel-scheduled','cancelled','expired','restricted')
              AND sp.status IN ('active','scheduled-removal','inactive') AND ba.status IN ('active','scheduled-removal')
              AND NOT EXISTS (SELECT 1 FROM billing_billingaccountsubscription blocked WHERE blocked.billing_account_id=a.id AND blocked.status='suspended')
        )
    "#).bind(business_id).bind(module).fetch_one(pool).await.map_err(BusinessError::Database)
}

/// Explicit read entry point. The normal resolver remains strict for every paid command.
pub async fn resolve_module_read_access(pool: &PgPool, principal: &Principal, selected_business_id: Option<&str>, module: &str) -> Result<ModuleAccessContext, BusinessError> {
    let mut access = resolve_module_access_inner(pool, principal, selected_business_id, module, true).await?;
    if !business_module_commercially_entitled(pool, &access.business.business_id, &access.module).await? {
        access.permissions.retain(|permission| permission.ends_with(".view"));
        access.permission_mode = "read_only".into();
    }
    Ok(access)
}

async fn module_commercially_entitled(
    pool: &PgPool,
    business_id: &str,
    module: &str,
) -> Result<bool, BusinessError> {
    business_module_commercially_entitled(pool, business_id, module).await
}

pub async fn resolve_module_access(
    pool: &PgPool,
    principal: &Principal,
    selected_business_id: Option<&str>,
    module: &str,
) -> Result<ModuleAccessContext, BusinessError> {
    resolve_module_access_inner(pool, principal, selected_business_id, module, false).await
}

async fn resolve_module_access_inner(
    pool: &PgPool, principal: &Principal, selected_business_id: Option<&str>, module: &str, read_only: bool,
) -> Result<ModuleAccessContext, BusinessError> {
    let module = module.trim().to_ascii_lowercase();
    if module.is_empty() {
        return Err(BusinessError::ModuleAccessDenied);
    }

    if principal_has_platform_tenant_access(pool, principal).await.map_err(BusinessError::Database)? {
        let selected = selected_business_id
            .map(str::trim)
            .filter(|value| !value.is_empty())
            .ok_or(BusinessError::SelectionRequired)?;
        Uuid::parse_str(selected).map_err(|_| BusinessError::InvalidSelection)?;
        let row = sqlx::query_as::<_, BusinessRow>(
            r#"SELECT id::text AS id, slug, name FROM documents_businessaccount WHERE id=$1::uuid AND is_active=TRUE"#,
        )
        .bind(selected)
        .fetch_optional(pool)
        .await
        .map_err(BusinessError::Database)?
        .ok_or(BusinessError::ModuleAccessDenied)?;
        if !module_commercially_entitled(pool, &row.id, &module).await?
            && !(read_only && business_module_retained_read_access(pool, &row.id, &module).await?) {
            return Err(BusinessError::ModuleEntitlementRequired);
        }
        audit_platform_tenant_access(pool, principal, &row.id, &module).await.map_err(BusinessError::Database)?;
        return owner_module_access(pool, row, &module).await;
    }

    let rows = sqlx::query_as::<_, ModuleBusinessRow>(
        r#"
        SELECT
            b.id::text AS id,
            b.slug,
            b.name,
            NULL::text AS membership_id,
            NULL::text AS role_id,
            NULL::text AS permission_mode,
            TRUE AS is_owner
        FROM documents_businessaccount b
        WHERE b.owner_id=$1 AND b.is_active=TRUE
        UNION ALL
        SELECT
            b.id::text AS id,
            b.slug,
            b.name,
            m.id::text AS membership_id,
            r.code AS role_id,
            a.permission_mode,
            FALSE AS is_owner
        FROM business_access_businessmembership m
        JOIN documents_businessaccount b ON b.id=m.business_id
        JOIN business_access_businessmoduleassignment a ON a.membership_id=m.id AND a.module=$2
        JOIN business_access_businessmodulerole r ON r.id=a.role_id AND r.is_active=TRUE
        WHERE m.user_id=$1 AND m.status='active' AND b.is_active=TRUE
        ORDER BY name, id
        "#,
    )
    .bind(principal.user_id)
    .bind(&module)
    .fetch_all(pool)
    .await
    .map_err(BusinessError::Database)?;

    let chosen = if let Some(selected) = selected_business_id.map(str::trim).filter(|value| !value.is_empty()) {
        Uuid::parse_str(selected).map_err(|_| BusinessError::InvalidSelection)?;
        rows.into_iter()
            .find(|row| row.id.eq_ignore_ascii_case(selected))
            .ok_or(BusinessError::ModuleAccessDenied)?
    } else {
        match rows.len() {
            0 => return Err(BusinessError::NoActiveBusiness),
            1 => rows.into_iter().next().expect("length checked"),
            _ => return Err(BusinessError::SelectionRequired),
        }
    };

    if !module_commercially_entitled(pool, &chosen.id, &module).await?
        && !(read_only && business_module_retained_read_access(pool, &chosen.id, &module).await?) {
        return Err(BusinessError::ModuleEntitlementRequired);
    }

    if chosen.is_owner {
        return owner_module_access(
            pool,
            BusinessRow { id: chosen.id, slug: chosen.slug, name: chosen.name },
            &module,
        )
        .await;
    }

    let membership_id = chosen.membership_id.ok_or(BusinessError::ModuleAccessDenied)?;
    let role_id = chosen.role_id.ok_or(BusinessError::ModuleAccessDenied)?;
    let permission_mode = chosen.permission_mode.unwrap_or_else(|| "inherit".into());

    let permissions = if permission_mode == "custom" {
        sqlx::query_scalar::<_, String>(
            r#"
            SELECT p.code
            FROM business_access_businessassignmentpermission ap
            JOIN business_access_businesspermission p ON p.id=ap.permission_id
            JOIN business_access_businessmoduleassignment a ON a.id=ap.assignment_id
            WHERE a.membership_id=$1::uuid AND a.module=$2 AND p.module=$2 AND p.is_active=TRUE
            ORDER BY p.code
            "#,
        )
        .bind(&membership_id)
        .bind(&module)
        .fetch_all(pool)
        .await
        .map_err(BusinessError::Database)?
    } else {
        sqlx::query_scalar::<_, String>(
            r#"
            SELECT p.code
            FROM business_access_businessrolepermission rp
            JOIN business_access_businesspermission p ON p.id=rp.permission_id
            JOIN business_access_businessmodulerole r ON r.id=rp.role_id
            JOIN business_access_businessmoduleassignment a ON a.role_id=r.id
            WHERE a.membership_id=$1::uuid AND a.module=$2 AND r.code=$3 AND p.module=$2 AND p.is_active=TRUE
            ORDER BY p.code
            "#,
        )
        .bind(&membership_id)
        .bind(&module)
        .bind(&role_id)
        .fetch_all(pool)
        .await
        .map_err(BusinessError::Database)?
    };

    let scopes = sqlx::query_as::<_, ModuleScopeGrant>(
        r#"
        SELECT s.scope_kind, s.scope_target_id, s.scope_label
        FROM business_access_businessscopegrant s
        JOIN business_access_businessmoduleassignment a ON a.id=s.assignment_id
        WHERE a.membership_id=$1::uuid AND a.module=$2
        ORDER BY s.scope_kind, s.scope_label, s.scope_target_id
        "#,
    )
    .bind(&membership_id)
    .bind(&module)
    .fetch_all(pool)
    .await
    .map_err(BusinessError::Database)?;
    if scopes.is_empty() {
        return Err(BusinessError::ModuleAccessDenied);
    }
    let broad_scope = scopes.iter().any(|scope| scope.scope_kind == "company");

    Ok(ModuleAccessContext {
        business: BusinessContext {
            business_id: chosen.id,
            slug: chosen.slug,
            name: chosen.name,
            role: "member".into(),
        },
        module,
        membership_id: Some(membership_id),
        role_id,
        permission_mode,
        permissions,
        scopes,
        broad_scope,
    })
}

async fn owner_module_access(
    pool: &PgPool,
    row: BusinessRow,
    module: &str,
) -> Result<ModuleAccessContext, BusinessError> {
    let permissions = sqlx::query_scalar::<_, String>(
        r#"SELECT code FROM business_access_businesspermission WHERE module=$1 AND is_active=TRUE ORDER BY code"#,
    )
    .bind(module)
    .fetch_all(pool)
    .await
    .map_err(BusinessError::Database)?;
    let role_id = if module == "inventory" { "inventory-admin".to_owned() } else { format!("{module}-owner") };
    Ok(ModuleAccessContext {
        business: BusinessContext {
            business_id: row.id,
            slug: row.slug,
            name: row.name,
            role: "owner".into(),
        },
        module: module.to_owned(),
        membership_id: None,
        role_id,
        permission_mode: "owner".into(),
        permissions,
        scopes: vec![ModuleScopeGrant {
            scope_kind: "company".into(),
            scope_target_id: "*".into(),
            scope_label: "Entire company".into(),
        }],
        broad_scope: true,
    })
}

fn to_business_context(row: BusinessRow) -> BusinessContext {
    BusinessContext {
        business_id: row.id,
        slug: row.slug,
        name: row.name,
        // Generic production routes remain owner-only until each module migrates to
        // resolve_module_access; this prevents Inventory membership from widening Documents/ZATCA.
        role: "owner".into(),
    }
}

fn read_public_key() -> Result<String, AuthConfigError> {
    let encoded = env::var("JWT_VERIFYING_KEY_B64").unwrap_or_default();
    if encoded.trim().is_empty() {
        return Err(AuthConfigError::MissingVerifyingKey);
    }
    use base64::{engine::general_purpose::STANDARD, Engine as _};
    let bytes = STANDARD.decode(encoded.trim()).map_err(AuthConfigError::InvalidBase64)?;
    String::from_utf8(bytes).map_err(AuthConfigError::InvalidUtf8)
}

fn parse_bool_env(key: &'static str, default: bool) -> Result<bool, AuthConfigError> {
    let value = match env::var(key) {
        Ok(value) => value,
        Err(_) => return Ok(default),
    };
    match value.trim().to_ascii_lowercase().as_str() {
        "1" | "true" | "yes" | "on" => Ok(true),
        "0" | "false" | "no" | "off" => Ok(false),
        _ => Err(AuthConfigError::InvalidBoolean { key, value }),
    }
}

fn bearer_token(authorization: Option<&str>) -> Result<&str, AuthError> {
    let value = authorization.ok_or(AuthError::MissingAuthorization)?.trim();
    let (scheme, token) = value.split_once(' ').ok_or(AuthError::InvalidAuthorization)?;
    if !scheme.eq_ignore_ascii_case("bearer") || token.trim().is_empty() {
        return Err(AuthError::InvalidAuthorization);
    }
    Ok(token.trim())
}

fn value_to_i64(value: &Value) -> Option<i64> {
    match value {
        Value::Number(number) => number.as_i64(),
        Value::String(value) => value.parse::<i64>().ok(),
        _ => None,
    }
}

fn database_invalid_uuid(error: &sqlx::Error) -> bool {
    error
        .as_database_error()
        .and_then(|db| db.code())
        .is_some_and(|code| code == "22P02")
}

fn normalize_pem(value: &str) -> String {
    value.replace("\\n", "\n")
}
