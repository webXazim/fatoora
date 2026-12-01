//! PostgreSQL regression for the production Rust delete implementation.
//! Run current Django migrations and fixtures/prepare_delete.py on a fresh
//! disposable docs_delete_test database, then set DOCGEN_DELETE_TEST_DATABASE_URL
//! and run cargo test -p docgen-documents --test document_delete -- --ignored.
use chrono::{DateTime, Utc};
use docgen_documents::{delete_document_authoritative, DocumentMutationError};
use sqlx::{postgres::PgPoolOptions, PgPool};
use uuid::Uuid;

async fn fixture(pool: &PgPool, number: &str) -> (Uuid, Uuid, i64, DateTime<Utc>) {
    sqlx::query_as("SELECT id, business_id, created_by_id, updated_at FROM documents_document WHERE document_number=$1")
        .bind(number).fetch_one(pool).await.unwrap()
}

async fn count(pool: &PgPool, table: &str, column: &str, id: Uuid) -> i64 {
    sqlx::query_scalar(&format!("SELECT COUNT(*) FROM {table} WHERE {column}=$1"))
        .bind(id).fetch_one(pool).await.unwrap()
}

#[tokio::test]
#[ignore = "requires a fresh migrated docs_delete_test PostgreSQL database and prepared fixtures"]
async fn delete_cleans_owned_records_and_retains_protected_documents_atomically() {
    let url = std::env::var("DOCGEN_DELETE_TEST_DATABASE_URL").expect("Set the isolated regression database URL");
    let pool = PgPoolOptions::new().max_connections(2).connect(&url).await.unwrap();
    let database: String = sqlx::query_scalar("SELECT current_database()").fetch_one(&pool).await.unwrap();
    assert_eq!(database, "docs_delete_test", "Never run deletion fixtures against another database");
    let children = ["documents_documentoutputpreference", "documents_documentgenerationrun",
        "documents_documentartifact", "documents_documentattachment", "documents_documentstatushistory", "zatca_zatcadocumentrecord"];

    for number in ["DELETE-OWNED", "DELETE-PREFERENCE-ONLY"] {
        let (id, business, actor, revision) = fixture(&pool, number).await;
        assert_eq!(count(&pool, children[0], "document_id", id).await, 1);
        // Reproduce the previous implementation against real migrated FKs.
        // Django creates deferred NO ACTION constraints rather than SQL cascades.
        let mut old_delete = pool.begin().await.unwrap();
        sqlx::query("DELETE FROM documents_document WHERE id=$1 AND business_id=$2")
            .bind(id).bind(business).execute(&mut *old_delete).await.unwrap();
        let previous_error = old_delete.commit().await.unwrap_err();
        assert_eq!(previous_error.as_database_error().unwrap().code().as_deref(), Some("23503"));
        assert_eq!(count(&pool, "documents_document", "id", id).await, 1);
        delete_document_authoritative(&pool, business, actor, id, Some(&revision.to_rfc3339())).await.unwrap();
        assert_eq!(count(&pool, "documents_document", "id", id).await, 0);
        for table in children { assert_eq!(count(&pool, table, "document_id", id).await, 0, "{table}"); }
        let audits: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM audits_auditevent WHERE action='document.deleted' AND target_id=$1")
            .bind(id.to_string()).fetch_one(&pool).await.unwrap();
        assert_eq!(audits, 1);
    }

    for number in ["DELETE-ISSUED", "DELETE-LOCKED", "DELETE-PHASE2", "DELETE-LINKED", "DELETE-LINK-TARGET",
        "DELETE-EVIDENCE", "DELETE-PARTIAL-EVIDENCE", "DELETE-MONEY", "DELETE-RELATED-MONEY", "DELETE-ACTIVE", "DELETE-STALE", "DELETE-ROLLBACK"] {
        let (id, business, actor, revision) = fixture(&pool, number).await;
        let expected = if number == "DELETE-STALE" { "2020-01-01T00:00:00Z".to_owned() } else { revision.to_rfc3339() };
        let error = delete_document_authoritative(&pool, business, actor, id, Some(&expected)).await.unwrap_err();
        assert!(matches!(error, DocumentMutationError::Immutable(_) | DocumentMutationError::Conflict(_)), "{number}: {error}");
        assert_eq!(count(&pool, "documents_document", "id", id).await, 1);
        assert_eq!(count(&pool, children[0], "document_id", id).await, 1);
        if number == "DELETE-EVIDENCE" || number == "DELETE-PARTIAL-EVIDENCE" {
            assert_eq!(count(&pool, "zatca_zatcadocumentrecord", "document_id", id).await, 1);
        }
        let audits: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM audits_auditevent WHERE action='document.deleted' AND target_id=$1")
            .bind(id.to_string()).fetch_one(&pool).await.unwrap();
        assert_eq!(audits, 0);
        if number == "DELETE-ROLLBACK" {
            for table in children { assert_eq!(count(&pool, table, "document_id", id).await, 1, "rollback {table}"); }
            let artifact: Option<Uuid> = sqlx::query_scalar("SELECT current_artifact_id FROM documents_document WHERE id=$1")
                .bind(id).fetch_one(&pool).await.unwrap();
            assert!(artifact.is_some());
        }
    }
    let (id, _, actor, revision) = fixture(&pool, "DELETE-STALE").await;
    assert!(matches!(delete_document_authoritative(&pool, Uuid::new_v4(), actor, id, Some(&revision.to_rfc3339())).await, Err(DocumentMutationError::NotFound)));
    assert_eq!(count(&pool, children[0], "document_id", id).await, 1);
}
