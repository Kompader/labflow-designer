CREATE VIEW test_overview AS
SELECT r.id AS run_id,s.code AS sample,b.code AS batch,p.name AS product,m.name AS method,
       w.version AS workflow_version,sv.version AS spec_version,
       sv.lower_limit,sv.upper_limit,sv.unit,
       res.calculated_value AS result,res.outcome,
       r.created_at,r.completed_at,
       CASE WHEN r.completed_at IS NOT NULL THEN 'Reviewed'
            WHEN res.id IS NOT NULL AND NOT EXISTS(
              SELECT 1 FROM workflow_steps ws
              WHERE ws.version_id=r.workflow_version_id AND ws.kind<>'review'
                AND NOT EXISTS(SELECT 1 FROM step_records sr WHERE sr.run_id=r.id AND sr.step_id=ws.id))
                 THEN 'Awaiting review'
            ELSE 'In progress' END AS status,
       (SELECT COUNT(*) FROM step_records sr WHERE sr.run_id=r.id) AS steps_done,
       (SELECT COUNT(*) FROM workflow_steps ws WHERE ws.version_id=r.workflow_version_id) AS steps_total
FROM test_runs r
JOIN samples s ON r.sample_id=s.id
JOIN batches b ON s.batch_id=b.id
JOIN products p ON b.product_id=p.id
JOIN methods m ON r.method_id=m.id
JOIN workflow_versions w ON r.workflow_version_id=w.id
JOIN specification_versions sv ON r.specification_version_id=sv.id
LEFT JOIN results res ON res.run_id=r.id;

CREATE VIEW batch_summary AS
SELECT batch,product,COUNT(*) AS tests,
       SUM(status='Reviewed') AS reviewed,
       SUM(status='Awaiting review') AS awaiting_review,
       SUM(CASE WHEN outcome='OUTSIDE' THEN 1 ELSE 0 END) AS outside_spec
FROM test_overview GROUP BY batch,product;

CREATE VIEW turnaround AS
SELECT run_id,sample,batch,method,
       ROUND((julianday(completed_at)-julianday(created_at))*24,2) AS hours
FROM test_overview WHERE completed_at IS NOT NULL;

CREATE VIEW calibration_status AS
SELECT name,calibration_due,
       CASE WHEN calibration_due<date('now') THEN 'Overdue' ELSE 'Current' END AS status
FROM instruments;

CREATE VIEW change_summary AS
SELECT c.id,c.kind,c.status,c.risk,u.name AS requester,c.requested_at,
       COUNT(v.id) AS checks_required,
       SUM(CASE WHEN v.outcome='pass' THEN 1 ELSE 0 END) AS checks_passed
FROM change_requests c JOIN users u ON u.id=c.requested_by
LEFT JOIN validation_checks v ON v.change_id=c.id GROUP BY c.id;
