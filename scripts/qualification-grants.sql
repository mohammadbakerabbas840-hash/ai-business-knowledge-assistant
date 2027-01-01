-- Run as knowledge_migrate after migrations or a no-owner/no-acl restore.
BEGIN;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM knowledge_runtime;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM knowledge_runtime;

GRANT SELECT, INSERT, UPDATE, DELETE ON
    users, password_reset_tokens, sessions, cache, cache_locks, jobs, job_batches,
    documents, conversations, messages, personal_access_tokens, organizations,
    organization_members, document_access_grants, conversation_documents, knowledge_bases,
    answer_feedback, workspace_invitations, business_reports, business_report_documents,
    conversation_shares, document_comments, conversation_comments, workspace_reviews,
    workspace_reviewers, review_notifications, review_notification_preferences
TO knowledge_runtime;

GRANT SELECT, INSERT, UPDATE ON workspace_daily_requests TO knowledge_runtime;
GRANT SELECT, INSERT ON failed_jobs, workspace_usage_events, document_publication_events,
    conversation_share_events, discussion_mention_events, discussion_events, workspace_review_events
TO knowledge_runtime;

-- Only grant sequence use on columns belonging to tables with INSERT permission.
DO $$
DECLARE seq regclass;
BEGIN
    FOR seq IN
        SELECT DISTINCT d.objid::regclass
        FROM pg_depend d JOIN pg_class c ON c.oid = d.objid
        WHERE d.classid = 'pg_class'::regclass AND d.refclassid = 'pg_class'::regclass
          AND c.relkind = 'S' AND c.relnamespace = 'public'::regnamespace
          AND d.deptype IN ('a', 'i')
          AND has_table_privilege('knowledge_runtime', d.refobjid, 'INSERT')
    LOOP
        EXECUTE format('GRANT USAGE ON SEQUENCE %s TO knowledge_runtime', seq);
    END LOOP;
END $$;
COMMIT;
