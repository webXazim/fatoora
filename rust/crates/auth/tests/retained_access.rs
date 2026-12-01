use docgen_auth::{
    business_module_commercially_entitled, business_module_retained_read_access,
    resolve_module_access, resolve_module_read_access, BusinessError, Principal,
};
use sqlx::postgres::PgPoolOptions;
use uuid::Uuid;

#[tokio::test]
#[ignore = "requires an isolated PostgreSQL QA database"]
async fn expired_assignment_preserves_reads_without_paid_commands_or_tenant_bypass() {
    let url = std::env::var("BILLING_TEST_DATABASE_URL").expect("isolated billing QA database required");
    let admin = PgPoolOptions::new().max_connections(2).connect(&url).await.unwrap();
    let schema = format!("billing_retained_{}", Uuid::new_v4().simple());
    sqlx::query(&format!("CREATE SCHEMA {schema}")).execute(&admin).await.unwrap();
    let search_path = format!("SET search_path TO {schema}");
    let pool = PgPoolOptions::new().max_connections(2).after_connect(move |conn, _| {
        let query = search_path.clone();
        Box::pin(async move { sqlx::query(&query).execute(conn).await?; Ok(()) })
    }).connect(&url).await.unwrap();
    sqlx::raw_sql(r#"
        CREATE TABLE documents_businessaccount(id uuid PRIMARY KEY, owner_id bigint, is_active bool, slug text, name text, created_at timestamptz);
        CREATE TABLE billing_billingaccount(id uuid PRIMARY KEY, owner_id bigint, status text);
        CREATE TABLE billing_billingaccountsubscription(id uuid PRIMARY KEY, billing_account_id uuid, status text, current_period_end timestamptz, cancellation_effective_at timestamptz, trial_end timestamptz, grace_until timestamptz);
        CREATE TABLE billing_billingproduct(id uuid PRIMARY KEY, code text, is_active bool);
        CREATE TABLE billing_billingsubscriptionproduct(id uuid PRIMARY KEY, subscription_id uuid, product_id uuid, status text, removal_effective_at timestamptz);
        CREATE TABLE billing_billingbusinessproductassignment(subscription_product_id uuid, business_id uuid, status text, removal_effective_at timestamptz);
        CREATE TABLE business_access_businessmembership(id uuid, business_id uuid, user_id bigint, status text);
        CREATE TABLE business_access_businessmoduleassignment(id uuid, membership_id uuid, module text, role_id uuid, permission_mode text);
        CREATE TABLE business_access_businessmodulerole(id uuid, code text, is_active bool);
        CREATE TABLE business_access_businesspermission(id uuid, code text, module text, is_active bool);
        CREATE TABLE business_access_businessscopegrant(assignment_id uuid, scope_kind text, scope_target_id text, scope_label text);
        CREATE TABLE business_access_businessassignmentpermission(assignment_id uuid, permission_id uuid);
        CREATE TABLE business_access_businessrolepermission(role_id uuid, permission_id uuid);
    "#).execute(&pool).await.unwrap();
    let business = Uuid::new_v4();
    let account = Uuid::new_v4();
    let subscription = Uuid::new_v4();
    let product = Uuid::new_v4();
    let subscription_product = Uuid::new_v4();
    sqlx::query("INSERT INTO documents_businessaccount VALUES($1,1,true,'qa','QA',now())").bind(business).execute(&pool).await.unwrap();
    sqlx::query("INSERT INTO billing_billingaccount VALUES($1,1,'active')").bind(account).execute(&pool).await.unwrap();
    sqlx::query("INSERT INTO billing_billingaccountsubscription VALUES($1,$2,'trialing',now()-interval '1 day',NULL,now()-interval '1 day',NULL)").bind(subscription).bind(account).execute(&pool).await.unwrap();
    sqlx::query("INSERT INTO billing_billingproduct VALUES($1,'inventory',true)").bind(product).execute(&pool).await.unwrap();
    sqlx::query("INSERT INTO billing_billingsubscriptionproduct VALUES($1,$2,$3,'active',NULL)").bind(subscription_product).bind(subscription).bind(product).execute(&pool).await.unwrap();
    sqlx::query("INSERT INTO billing_billingbusinessproductassignment VALUES($1,$2,'active',NULL)").bind(subscription_product).bind(business).execute(&pool).await.unwrap();
    sqlx::query("INSERT INTO business_access_businesspermission VALUES($1,'inventory.master.view','inventory',true),($2,'inventory.master.manage','inventory',true)").bind(Uuid::new_v4()).bind(Uuid::new_v4()).execute(&pool).await.unwrap();
    let owner = Principal { user_id: 1, username: "owner".into(), is_staff: false, is_superuser: false, session_id: None };
    let foreign = Principal { user_id: 2, username: "foreign".into(), ..owner.clone() };
    let business_id = business.to_string();
    for status in ["trialing", "active", "expired", "cancelled", "restricted"] {
        sqlx::query("UPDATE billing_billingaccountsubscription SET status=$1").bind(status).execute(&pool).await.unwrap();
        assert!(!business_module_commercially_entitled(&pool, &business_id, "inventory").await.unwrap());
        assert!(business_module_retained_read_access(&pool, &business_id, "inventory").await.unwrap());
        assert!(matches!(resolve_module_access(&pool, &owner, Some(&business_id), "inventory").await, Err(BusinessError::ModuleEntitlementRequired)));
        let access = resolve_module_read_access(&pool, &owner, Some(&business_id), "inventory").await.unwrap();
        assert!(access.has_permission("inventory.master.view"));
        assert!(!access.has_permission("inventory.master.manage"));
        assert!(resolve_module_read_access(&pool, &foreign, Some(&business_id), "inventory").await.is_err());
        assert!(!business_module_retained_read_access(&pool, &business_id, "payroll").await.unwrap());
    }
    // Security suspension is distinct from expiry and overrides historical evidence.
    for statement in [
        "UPDATE billing_billingaccount SET status='suspended'",
        "UPDATE billing_billingaccountsubscription SET status='suspended'",
        "UPDATE billing_billingsubscriptionproduct SET status='suspended'",
        "UPDATE billing_billingbusinessproductassignment SET status='inactive'",
        "UPDATE documents_businessaccount SET is_active=false",
    ] {
        sqlx::query(statement).execute(&pool).await.unwrap();
        assert!(!business_module_retained_read_access(&pool, &business_id, "inventory").await.unwrap());
        sqlx::raw_sql("UPDATE billing_billingaccount SET status='active'; UPDATE billing_billingaccountsubscription SET status='expired'; UPDATE billing_billingsubscriptionproduct SET status='active'; UPDATE billing_billingbusinessproductassignment SET status='active'; UPDATE documents_businessaccount SET is_active=true;").execute(&pool).await.unwrap();
    }
    pool.close().await;
    sqlx::query(&format!("DROP SCHEMA {schema} CASCADE")).execute(&admin).await.unwrap();
}
