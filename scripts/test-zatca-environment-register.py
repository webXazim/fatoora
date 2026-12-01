"""Run the actual register SQL against an isolated, temporary PostgreSQL fixture.

Requires the locally cached postgres:16-alpine Docker image. No ports, network,
tenant databases, or application credentials are used.
"""
from pathlib import Path
import re
import subprocess
import time
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
source = (ROOT / 'rust/services/api/src/zatca_scale_api.rs').read_text(encoding='utf-8')
base = re.search(r'const BASE_CTE: &str = r#"(.*?)"#;', source, re.S).group(1)
activity = re.search(r'async fn fetch_activity_rows.*?let filter = r#"(.*?)"#;', source, re.S).group(1)
activity_count = re.search(r'let activity:i64=sqlx::query_scalar\(r#"(.*?)"#\)', source, re.S).group(1)
compliance_source = (ROOT / 'rust/services/api/src/zatca_compliance_audit_api.rs').read_text(encoding='utf-8')
compliance_boundary = 'WHERE d.business_id=$1::uuid' + compliance_source.split('WHERE d.business_id=$1::uuid', 1)[1].split('), enriched AS', 1)[0]
compliance_query = "SELECT COUNT(*) FROM documents_document d JOIN zatca_zatcadocumentrecord r ON r.document_id=d.id AND r.business_id=d.business_id AND r.phase_level='phase2' LEFT JOIN zatca_zatcaintegrationprofile p ON p.id=r.integration_profile_id " + compliance_boundary
uid = lambda number: str(UUID(int=number))
business = uid(1)
branch = uid(10)
other_branch = uid(11)


def bind(sql, broad=True):
    params = {1: f"'{business}'", 2: 'TRUE' if broad else 'FALSE', 3: f"ARRAY['{branch}']::text[]", 4: "ARRAY[]::text[]", 5: "''"}
    return re.sub(r'\$(\d+)', lambda match: params[int(match[1])], sql)


def check(query, expected, label):
    return f"DO $$ BEGIN IF ({query}) IS DISTINCT FROM ({expected}) THEN RAISE EXCEPTION '{label}'; END IF; END $$;\n"


sql = """
CREATE TEMP TABLE documents_documentdefinition(id uuid,code text);
CREATE TEMP TABLE parties_businessparty(id uuid,name text);
CREATE TEMP TABLE zatca_zatcaintegrationprofile(id uuid,environment text,issuing_branch_id uuid,device_id text);
CREATE TEMP TABLE documents_document(id uuid,business_id uuid,definition_id uuid,document_number text,input_payload jsonb DEFAULT '{}',metadata jsonb DEFAULT '{}',issue_date date,due_date date,total_amount numeric,tax_amount numeric,outstanding_amount numeric,paid_amount numeric,status text,buyer_party_id uuid,created_at timestamptz DEFAULT NOW(),updated_at timestamptz DEFAULT NOW(),document_mode text);
CREATE TEMP TABLE zatca_zatcadocumentrecord(id uuid,document_id uuid,business_id uuid,phase_level text,invoice_profile text,compliance_status text,sdk_validation_status text,validation_errors jsonb,integration_profile_id uuid);
CREATE TEMP TABLE zatca_zatcasubmissionattempt(id uuid,record_id uuid,business_id uuid,action text,status text,remote_status text,remote_severity text,remote_message text,error_message text,is_retryable boolean DEFAULT FALSE,completed_at timestamptz DEFAULT NOW(),submitted_at timestamptz DEFAULT NOW(),created_at timestamptz DEFAULT NOW());
CREATE TEMP TABLE zatca_zatcareportingjob(record_id uuid,status text,first_due_at timestamptz);
"""
sql += f"INSERT INTO documents_documentdefinition VALUES ('{uid(2)}','vat_invoice');\n"
for number, environment, branch_id in [(20, 'production', branch), (21, 'simulation', branch), (22, 'sandbox', branch), (23, 'production', other_branch)]:
    sql += f"INSERT INTO zatca_zatcaintegrationprofile VALUES ('{uid(number)}','{environment}','{branch_id}','EGS-{number}');\n"
# Two genuine production documents; all other records must be excluded.
fixtures = [
    (100, 20, 'zatca_phase2_production', '{}', 100),
    (101, 23, 'zatca_phase2_production', '{}', 25),
    (102, 21, 'zatca_phase2_sandbox', '{}', 1000),
    (103, 22, 'zatca_phase2_sandbox', '{}', 2000),
    (104, 20, 'zatca_phase2_production', '{"zatca_compliance_sample":true}', 3000),
    (105, 20, 'zatca_phase2_production', '{"zatca_compliance_only":true}', 4000),
    (106, 21, 'zatca_phase2_production', '{}', 5000),
    (107, 20, 'general', '{}', 6000),
]
for number, profile_number, mode, metadata, amount in fixtures:
    doc, record = uid(number), uid(number + 100)
    sql += f"INSERT INTO documents_document(id,business_id,definition_id,document_number,metadata,issue_date,total_amount,tax_amount,outstanding_amount,paid_amount,status,document_mode) VALUES ('{doc}','{business}','{uid(2)}','INV-{number}','{metadata}','2026-10-16',{amount},15,0,0,'issued','{mode}');\n"
    sql += f"INSERT INTO zatca_zatcadocumentrecord VALUES ('{record}','{doc}','{business}','phase2','standard','phase2_accepted','passed','{{}}','{uid(profile_number)}');\n"
    sql += f"INSERT INTO zatca_zatcasubmissionattempt(id,record_id,business_id,action,status,remote_status,remote_severity,remote_message,error_message) VALUES ('{uid(number + 200)}','{record}','{business}','clearance','succeeded','CLEARED','','Accepted','');\n"

sql += check(bind(base) + 'SELECT COUNT(*) FROM base', '2', 'production register contains test/sample records')
sql += check(bind(base) + 'SELECT SUM(total_amount::numeric) FROM base', '125', 'production totals contain test amounts')
sql += check(bind(base, False) + 'SELECT COUNT(*) FROM base', '1', 'production branch scope was lost')
sql += check('SELECT COUNT(*) ' + bind(activity), '2', 'activity rows/export contain test/sample records')
sql += check(bind(activity_count), '2', 'activity summary contains test/sample records')
sql += check('SELECT COUNT(*) ' + bind(activity, False), '1', 'activity branch scope was lost')
sql += check(bind(compliance_query), '2', 'compliance reports/exports contain test/sample records')
sql += check(bind(compliance_query, False), '1', 'compliance report branch scope was lost')
sql += "SELECT 'PASS: eight PostgreSQL checks: production rows, totals, activity/export, compliance reports and branch scopes exclude simulation, sandbox, compliance samples and mismatched profiles.';"

if __name__ == '__main__':
    name = 'docs-zatca-environment-register-qa'
    created = False
    try:
        subprocess.run(['docker', 'run', '--rm', '--name', name, '--network', 'none', '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', '-d', 'postgres:16-alpine'], check=True, capture_output=True, text=True, timeout=45)
        created = True
        for _ in range(60):
            ready = subprocess.run(['docker', 'exec', name, 'pg_isready', '-U', 'postgres'], capture_output=True, timeout=5)
            if ready.returncode == 0:
                break
            time.sleep(.25)
        else:
            raise RuntimeError('Temporary PostgreSQL did not become ready')
        result = subprocess.run(['docker', 'exec', '-i', name, 'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-U', 'postgres'], input=sql, text=True, capture_output=True, timeout=30)
        print(result.stdout.strip())
        if result.returncode:
            raise RuntimeError(result.stderr)
    finally:
        if created:
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=15, check=True)
