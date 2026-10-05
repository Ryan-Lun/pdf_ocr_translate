IF SCHEMA_ID(N'translation') IS NULL
    EXEC(N'CREATE SCHEMA [translation]');
GO

IF OBJECT_ID(N'translation.users', N'U') IS NULL
BEGIN
    CREATE TABLE translation.users (
        id int IDENTITY(1,1) NOT NULL,
        work_id nvarchar(100) NOT NULL,
        display_name nvarchar(200) NULL,
        email nvarchar(200) NULL,
        is_active bit NOT NULL CONSTRAINT DF_translation_users_is_active DEFAULT (1),
        created_at datetime2(6) NOT NULL CONSTRAINT DF_translation_users_created_at DEFAULT (SYSUTCDATETIME()),
        last_login_at datetime2(6) NULL,
        CONSTRAINT PK_translation_users PRIMARY KEY CLUSTERED (id),
        CONSTRAINT UQ_translation_users_work_id UNIQUE (work_id)
    );
END;
GO

IF OBJECT_ID(N'translation.roles', N'U') IS NULL
BEGIN
    CREATE TABLE translation.roles (
        id int IDENTITY(1,1) NOT NULL,
        name nvarchar(50) NOT NULL,
        CONSTRAINT PK_translation_roles PRIMARY KEY CLUSTERED (id),
        CONSTRAINT UQ_translation_roles_name UNIQUE (name)
    );
END;
GO

IF OBJECT_ID(N'translation.user_roles', N'U') IS NULL
BEGIN
    CREATE TABLE translation.user_roles (
        user_id int NOT NULL,
        role_id int NOT NULL,
        CONSTRAINT PK_translation_user_roles PRIMARY KEY CLUSTERED (user_id, role_id),
        CONSTRAINT UQ_translation_user_roles_user_id UNIQUE (user_id),
        CONSTRAINT FK_translation_user_roles_users FOREIGN KEY (user_id) REFERENCES translation.users(id) ON DELETE CASCADE,
        CONSTRAINT FK_translation_user_roles_roles FOREIGN KEY (role_id) REFERENCES translation.roles(id) ON DELETE CASCADE
    );
END;
GO

IF OBJECT_ID(N'translation.jobs', N'U') IS NULL
BEGIN
    CREATE TABLE translation.jobs (
        job_id char(32) NOT NULL,
        job_type varchar(50) NOT NULL,
        status varchar(30) NOT NULL,
        stage varchar(50) NULL,
        progress float NOT NULL CONSTRAINT DF_translation_jobs_progress DEFAULT (0),
        job_name nvarchar(255) NULL,
        owner_work_id nvarchar(100) NULL,
        target_lang varchar(20) NULL,
        document_mode varchar(20) NULL,
        payload_json nvarchar(max) NULL,
        error_message nvarchar(max) NULL,
        cancel_requested bit NOT NULL CONSTRAINT DF_translation_jobs_cancel_requested DEFAULT (0),
        retry_count int NOT NULL CONSTRAINT DF_translation_jobs_retry_count DEFAULT (0),
        worker_id varchar(100) NULL,
        started_at datetime2(6) NULL,
        completed_at datetime2(6) NULL,
        created_at datetime2(6) NOT NULL CONSTRAINT DF_translation_jobs_created_at DEFAULT (SYSUTCDATETIME()),
        updated_at datetime2(6) NOT NULL CONSTRAINT DF_translation_jobs_updated_at DEFAULT (SYSUTCDATETIME()),
        CONSTRAINT PK_translation_jobs PRIMARY KEY CLUSTERED (job_id)
    );
END;
GO

IF OBJECT_ID(N'translation.job_artifacts', N'U') IS NULL
BEGIN
    CREATE TABLE translation.job_artifacts (
        id bigint IDENTITY(1,1) NOT NULL,
        job_id char(32) NOT NULL,
        artifact_type varchar(50) NOT NULL,
        file_path nvarchar(1000) NOT NULL,
        created_at datetime2(6) NOT NULL CONSTRAINT DF_translation_job_artifacts_created_at DEFAULT (SYSUTCDATETIME()),
        CONSTRAINT PK_translation_job_artifacts PRIMARY KEY CLUSTERED (id),
        CONSTRAINT FK_translation_job_artifacts_jobs FOREIGN KEY (job_id) REFERENCES translation.jobs(job_id)
    );
END;
GO

IF OBJECT_ID(N'translation.job_events', N'U') IS NULL
BEGIN
    CREATE TABLE translation.job_events (
        id bigint IDENTITY(1,1) NOT NULL,
        job_id char(32) NOT NULL,
        event_type varchar(50) NOT NULL,
        stage varchar(50) NULL,
        message nvarchar(max) NULL,
        created_at datetime2(6) NOT NULL CONSTRAINT DF_translation_job_events_created_at DEFAULT (SYSUTCDATETIME()),
        CONSTRAINT PK_translation_job_events PRIMARY KEY CLUSTERED (id),
        CONSTRAINT FK_translation_job_events_jobs FOREIGN KEY (job_id) REFERENCES translation.jobs(job_id)
    );
END;
GO

IF OBJECT_ID(N'translation.editor_presence', N'U') IS NULL
BEGIN
    CREATE TABLE translation.editor_presence (
        job_id char(32) NOT NULL,
        work_id nvarchar(100) NOT NULL,
        display_name nvarchar(200) NULL,
        remote_addr nvarchar(100) NULL,
        user_agent nvarchar(500) NULL,
        created_at datetime2(6) NOT NULL CONSTRAINT DF_translation_editor_presence_created_at DEFAULT (SYSUTCDATETIME()),
        last_seen_at datetime2(6) NOT NULL CONSTRAINT DF_translation_editor_presence_last_seen_at DEFAULT (SYSUTCDATETIME()),
        CONSTRAINT PK_translation_editor_presence PRIMARY KEY CLUSTERED (job_id, work_id),
        CONSTRAINT FK_translation_editor_presence_jobs FOREIGN KEY (job_id) REFERENCES translation.jobs(job_id)
    );
END;
GO

IF OBJECT_ID(N'translation.audit_logs', N'U') IS NULL
BEGIN
    CREATE TABLE translation.audit_logs (
        id bigint IDENTITY(1,1) NOT NULL,
        created_at datetime2(6) NOT NULL CONSTRAINT DF_translation_audit_logs_created_at DEFAULT (SYSUTCDATETIME()),
        action nvarchar(200) NOT NULL,
        work_id nvarchar(100) NULL,
        detail_json nvarchar(max) NULL,
        job_id char(32) NULL,
        request_path nvarchar(500) NULL,
        remote_addr nvarchar(100) NULL,
        CONSTRAINT PK_translation_audit_logs PRIMARY KEY CLUSTERED (id)
    );
END;
GO

IF OBJECT_ID(N'translation.system_error_logs', N'U') IS NULL
BEGIN
    CREATE TABLE translation.system_error_logs (
        id bigint IDENTITY(1,1) NOT NULL,
        created_at datetime2(6) NOT NULL CONSTRAINT DF_translation_system_error_logs_created_at DEFAULT (SYSUTCDATETIME()),
        level nvarchar(20) NOT NULL CONSTRAINT DF_translation_system_error_logs_level DEFAULT (N'ERROR'),
        component nvarchar(200) NOT NULL,
        message nvarchar(500) NOT NULL,
        error_type nvarchar(200) NULL,
        detail_json nvarchar(max) NULL,
        job_id char(32) NULL,
        request_path nvarchar(500) NULL,
        remote_addr nvarchar(100) NULL,
        CONSTRAINT PK_translation_system_error_logs PRIMARY KEY CLUSTERED (id)
    );
END;
GO

IF OBJECT_ID(N'translation.document_templates', N'U') IS NULL
BEGIN
    CREATE TABLE translation.document_templates (
        template_id char(32) NOT NULL,
        name nvarchar(255) NOT NULL CONSTRAINT DF_translation_document_templates_name DEFAULT (N''),
        display_name nvarchar(255) NULL,
        owner_work_id nvarchar(100) NULL,
        source_job_id varchar(32) NULL,
        status varchar(20) NOT NULL CONSTRAINT DF_translation_document_templates_status DEFAULT ('saved'),
        payload_json nvarchar(max) NULL,
        created_at datetime2(6) NOT NULL CONSTRAINT DF_translation_document_templates_created_at DEFAULT (SYSUTCDATETIME()),
        updated_at datetime2(6) NOT NULL CONSTRAINT DF_translation_document_templates_updated_at DEFAULT (SYSUTCDATETIME()),
        CONSTRAINT PK_translation_document_templates PRIMARY KEY CLUSTERED (template_id)
    );
END;
GO


IF OBJECT_ID(N'translation.department_glossary_libraries', N'U') IS NULL
BEGIN
    CREATE TABLE translation.department_glossary_libraries (
        id int IDENTITY(1,1) NOT NULL,
        code varchar(100) NOT NULL,
        name nvarchar(200) NOT NULL,
        department_code nvarchar(100) NOT NULL,
        is_default bit NOT NULL CONSTRAINT DF_translation_department_glossary_libraries_is_default DEFAULT (0),
        is_active bit NOT NULL CONSTRAINT DF_translation_department_glossary_libraries_is_active DEFAULT (1),
        created_at datetime2(6) NOT NULL,
        updated_at datetime2(6) NOT NULL,
        CONSTRAINT PK_department_glossary_libraries PRIMARY KEY CLUSTERED (id)
    );
END;
GO

IF OBJECT_ID(N'translation.department_glossary_entries', N'U') IS NULL
BEGIN
    CREATE TABLE translation.department_glossary_entries (
        id int IDENTITY(1,1) NOT NULL,
        library_id int NOT NULL,
        source_lang varchar(20) NOT NULL,
        target_lang varchar(20) NOT NULL,
        source_term nvarchar(500) NOT NULL,
        target_term nvarchar(max) NOT NULL,
        validation_type varchar(30) NOT NULL CONSTRAINT DF_department_glossary_entries_validation_type DEFAULT ('strict_required'),
        classification_source varchar(20) NOT NULL CONSTRAINT DF_department_glossary_entries_classification_source DEFAULT ('legacy'),
        classification_status varchar(30) NOT NULL CONSTRAINT DF_department_glossary_entries_classification_status DEFAULT ('not_classified'),
        suggested_validation_type varchar(30) NULL,
        classification_reason nvarchar(240) NULL,
        classifier_model nvarchar(200) NULL,
        classified_at datetimeoffset NULL,
        status varchar(20) NOT NULL,
        priority int NOT NULL,
        notes nvarchar(max) NULL,
        created_by_work_id nvarchar(100) NULL,
        updated_by_work_id nvarchar(100) NULL,
        created_at datetime2(6) NOT NULL,
        updated_at datetime2(6) NOT NULL,
        CONSTRAINT PK_department_glossary_entries PRIMARY KEY CLUSTERED (id),
        CONSTRAINT UQ_department_glossary_entries_term_status UNIQUE (library_id, source_lang, target_lang, source_term, status),
        CONSTRAINT FK_department_glossary_entries_libraries FOREIGN KEY (library_id) REFERENCES translation.department_glossary_libraries(id)
    );
END;
GO

IF OBJECT_ID(N'translation.department_glossary_term_variants', N'U') IS NULL
BEGIN
    CREATE TABLE translation.department_glossary_term_variants (
        id int IDENTITY(1,1) NOT NULL,
        entry_id int NOT NULL,
        library_id int NOT NULL,
        source_lang varchar(20) NOT NULL,
        target_lang varchar(20) NOT NULL,
        approved_variant nvarchar(500) NOT NULL,
        status varchar(20) NOT NULL CONSTRAINT DF_department_glossary_term_variants_status DEFAULT ('approved'),
        reviewed_by_work_id nvarchar(100) NULL,
        reviewed_at datetimeoffset NULL,
        created_at datetime2(6) NOT NULL,
        updated_at datetime2(6) NOT NULL,
        CONSTRAINT PK_department_glossary_term_variants PRIMARY KEY CLUSTERED (id),
        CONSTRAINT FK_department_glossary_term_variants_entries FOREIGN KEY (entry_id) REFERENCES translation.department_glossary_entries(id),
        CONSTRAINT FK_department_glossary_term_variants_libraries FOREIGN KEY (library_id) REFERENCES translation.department_glossary_libraries(id),
        CONSTRAINT UQ_department_glossary_term_variants_entry_variant_status UNIQUE (entry_id, approved_variant, status)
    );
END;
GO

IF OBJECT_ID(N'translation.glossary_classification_previews', N'U') IS NULL
BEGIN
    CREATE TABLE translation.glossary_classification_previews (
        preview_id varchar(32) NOT NULL,
        library_id int NOT NULL,
        owner_work_id nvarchar(100) NOT NULL,
        job_id varchar(32) NULL,
        status varchar(30) NOT NULL,
        total_count int NOT NULL,
        completed_count int NOT NULL,
        expires_at datetimeoffset NOT NULL,
        created_at datetimeoffset NOT NULL,
        updated_at datetimeoffset NOT NULL,
        CONSTRAINT PK_glossary_classification_previews PRIMARY KEY CLUSTERED (preview_id)
    );
END;
GO

IF OBJECT_ID(N'translation.glossary_classification_preview_items', N'U') IS NULL
BEGIN
    CREATE TABLE translation.glossary_classification_preview_items (
        id int IDENTITY(1,1) NOT NULL,
        preview_id varchar(32) NOT NULL,
        item_id varchar(64) NOT NULL,
        row_number int NOT NULL,
        source_term nvarchar(500) NULL,
        target_term nvarchar(max) NULL,
        strict_required bit NOT NULL,
        status varchar(30) NOT NULL,
        validation_type varchar(30) NULL,
        suggested_validation_type varchar(30) NULL,
        classification_source varchar(20) NULL,
        classification_status varchar(30) NULL,
        classification_reason nvarchar(240) NULL,
        classifier_model nvarchar(200) NULL,
        suggested_variants_json nvarchar(max) NULL,
        approved_variants_json nvarchar(max) NULL,
        reviewed_validation_type varchar(30) NULL,
        reviewed_at datetimeoffset NULL,
        error_message nvarchar(500) NULL,
        created_at datetimeoffset NOT NULL,
        updated_at datetimeoffset NOT NULL,
        CONSTRAINT PK_glossary_classification_preview_items PRIMARY KEY CLUSTERED (id),
        CONSTRAINT UQ_glossary_classification_preview_items_item UNIQUE (preview_id, item_id)
    );
END;
GO

IF OBJECT_ID(N'translation.glossary_audit_events', N'U') IS NULL
BEGIN
    CREATE TABLE translation.glossary_audit_events (
        id int IDENTITY(1,1) NOT NULL,
        created_at datetime2(6) NOT NULL,
        actor_work_id nvarchar(100) NOT NULL,
        action varchar(50) NOT NULL,
        target_type varchar(50) NOT NULL,
        target_id int NOT NULL,
        before_json nvarchar(max) NULL,
        after_json nvarchar(max) NULL,
        CONSTRAINT PK_glossary_audit_events PRIMARY KEY CLUSTERED (id)
    );
END;
GO

IF OBJECT_ID(N'translation.translation_memory_entries', N'U') IS NULL
BEGIN
    CREATE TABLE translation.translation_memory_entries (
        id int IDENTITY(1,1) NOT NULL,
        source_text nvarchar(max) NOT NULL,
        source_normalized nvarchar(max) NOT NULL,
        source_hash varchar(64) NOT NULL,
        target_text nvarchar(max) NOT NULL,
        source_lang varchar(20) NOT NULL,
        target_lang varchar(20) NOT NULL,
        document_mode varchar(20) NOT NULL,
        status varchar(20) NOT NULL,
        source nvarchar(100) NULL,
        source_job_id varchar(32) NULL,
        source_metadata_json nvarchar(max) NULL,
        notes nvarchar(max) NULL,
        exact_reuse_count int NOT NULL,
        reference_count int NOT NULL,
        created_at datetime2(6) NOT NULL,
        updated_at datetime2(6) NOT NULL,
        last_used_at datetime2(6) NULL,
        last_referenced_at datetime2(6) NULL,
        CONSTRAINT PK_translation_memory_entries PRIMARY KEY CLUSTERED (id)
    );
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_jobs_status_created_at' AND object_id = OBJECT_ID(N'translation.jobs'))
    CREATE INDEX IX_translation_jobs_status_created_at ON translation.jobs (status, created_at);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_jobs_job_type_updated_at' AND object_id = OBJECT_ID(N'translation.jobs'))
    CREATE INDEX IX_translation_jobs_job_type_updated_at ON translation.jobs (job_type, updated_at DESC);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_jobs_owner_work_id' AND object_id = OBJECT_ID(N'translation.jobs'))
    CREATE INDEX IX_translation_jobs_owner_work_id ON translation.jobs (owner_work_id);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_jobs_cancel_requested_status' AND object_id = OBJECT_ID(N'translation.jobs'))
    CREATE INDEX IX_translation_jobs_cancel_requested_status ON translation.jobs (cancel_requested, status);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_job_artifacts_job_id' AND object_id = OBJECT_ID(N'translation.job_artifacts'))
    CREATE INDEX IX_translation_job_artifacts_job_id ON translation.job_artifacts (job_id);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_job_events_job_id_created_at' AND object_id = OBJECT_ID(N'translation.job_events'))
    CREATE INDEX IX_translation_job_events_job_id_created_at ON translation.job_events (job_id, created_at DESC);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_editor_presence_last_seen_at' AND object_id = OBJECT_ID(N'translation.editor_presence'))
    CREATE INDEX IX_translation_editor_presence_last_seen_at ON translation.editor_presence (last_seen_at DESC);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_glossary_audit_events_target' AND object_id = OBJECT_ID(N'translation.glossary_audit_events'))
    CREATE INDEX IX_glossary_audit_events_target ON translation.glossary_audit_events (target_type, target_id, created_at);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_glossary_audit_events_actor' AND object_id = OBJECT_ID(N'translation.glossary_audit_events'))
    CREATE INDEX IX_glossary_audit_events_actor ON translation.glossary_audit_events (actor_work_id, created_at);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_glossary_audit_events_action' AND object_id = OBJECT_ID(N'translation.glossary_audit_events'))
    CREATE INDEX IX_glossary_audit_events_action ON translation.glossary_audit_events (action, created_at);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_audit_logs_created_at' AND object_id = OBJECT_ID(N'translation.audit_logs'))
    CREATE INDEX IX_translation_audit_logs_created_at ON translation.audit_logs (created_at DESC);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_audit_logs_work_id_created_at' AND object_id = OBJECT_ID(N'translation.audit_logs'))
    CREATE INDEX IX_translation_audit_logs_work_id_created_at ON translation.audit_logs (work_id, created_at DESC);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_audit_logs_job_id_created_at' AND object_id = OBJECT_ID(N'translation.audit_logs'))
    CREATE INDEX IX_translation_audit_logs_job_id_created_at ON translation.audit_logs (job_id, created_at DESC);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_system_error_logs_created_at' AND object_id = OBJECT_ID(N'translation.system_error_logs'))
    CREATE INDEX IX_translation_system_error_logs_created_at ON translation.system_error_logs (created_at DESC);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_system_error_logs_component_created_at' AND object_id = OBJECT_ID(N'translation.system_error_logs'))
    CREATE INDEX IX_translation_system_error_logs_component_created_at ON translation.system_error_logs (component, created_at DESC);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_system_error_logs_job_id_created_at' AND object_id = OBJECT_ID(N'translation.system_error_logs'))
    CREATE INDEX IX_translation_system_error_logs_job_id_created_at ON translation.system_error_logs (job_id, created_at DESC);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_document_templates_source_job_id' AND object_id = OBJECT_ID(N'translation.document_templates'))
    CREATE INDEX IX_translation_document_templates_source_job_id ON translation.document_templates (source_job_id);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_document_templates_owner_work_id' AND object_id = OBJECT_ID(N'translation.document_templates'))
    CREATE INDEX IX_translation_document_templates_owner_work_id ON translation.document_templates (owner_work_id);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_document_templates_updated_at' AND object_id = OBJECT_ID(N'translation.document_templates'))
    CREATE INDEX IX_translation_document_templates_updated_at ON translation.document_templates (updated_at DESC);
GO


IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_department_glossary_term_variants_lookup' AND object_id = OBJECT_ID(N'translation.department_glossary_term_variants'))
    CREATE INDEX IX_department_glossary_term_variants_lookup ON translation.department_glossary_term_variants (library_id, source_lang, target_lang, status);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_department_glossary_libraries_code' AND object_id = OBJECT_ID(N'translation.department_glossary_libraries'))
    CREATE UNIQUE INDEX IX_department_glossary_libraries_code ON translation.department_glossary_libraries (code);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_department_glossary_libraries_department_code' AND object_id = OBJECT_ID(N'translation.department_glossary_libraries'))
    CREATE INDEX IX_department_glossary_libraries_department_code ON translation.department_glossary_libraries (department_code);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_department_glossary_libraries_is_active' AND object_id = OBJECT_ID(N'translation.department_glossary_libraries'))
    CREATE INDEX IX_department_glossary_libraries_is_active ON translation.department_glossary_libraries (is_active);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_department_glossary_libraries_active_default' AND object_id = OBJECT_ID(N'translation.department_glossary_libraries'))
    CREATE INDEX IX_department_glossary_libraries_active_default ON translation.department_glossary_libraries (is_active, is_default);
GO

IF COL_LENGTH(N'translation.department_glossary_entries', N'validation_type') IS NULL
    ALTER TABLE translation.department_glossary_entries ADD validation_type varchar(30) NOT NULL CONSTRAINT DF_department_glossary_entries_validation_type DEFAULT ('strict_required');
GO

IF COL_LENGTH(N'translation.department_glossary_entries', N'classification_source') IS NULL
    ALTER TABLE translation.department_glossary_entries ADD classification_source varchar(20) NOT NULL CONSTRAINT DF_department_glossary_entries_classification_source DEFAULT ('legacy');
GO

IF COL_LENGTH(N'translation.department_glossary_entries', N'classification_status') IS NULL
    ALTER TABLE translation.department_glossary_entries ADD classification_status varchar(30) NOT NULL CONSTRAINT DF_department_glossary_entries_classification_status DEFAULT ('not_classified');
GO

IF COL_LENGTH(N'translation.department_glossary_entries', N'suggested_validation_type') IS NULL
    ALTER TABLE translation.department_glossary_entries ADD suggested_validation_type varchar(30) NULL;
GO

IF COL_LENGTH(N'translation.department_glossary_entries', N'classification_reason') IS NULL
    ALTER TABLE translation.department_glossary_entries ADD classification_reason nvarchar(240) NULL;
GO

IF COL_LENGTH(N'translation.department_glossary_entries', N'classifier_model') IS NULL
    ALTER TABLE translation.department_glossary_entries ADD classifier_model nvarchar(200) NULL;
GO

IF COL_LENGTH(N'translation.department_glossary_entries', N'classified_at') IS NULL
    ALTER TABLE translation.department_glossary_entries ADD classified_at datetimeoffset NULL;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_department_glossary_entries_library_id' AND object_id = OBJECT_ID(N'translation.department_glossary_entries'))
    CREATE INDEX IX_department_glossary_entries_library_id ON translation.department_glossary_entries (library_id);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_department_glossary_entries_source_lang' AND object_id = OBJECT_ID(N'translation.department_glossary_entries'))
    CREATE INDEX IX_department_glossary_entries_source_lang ON translation.department_glossary_entries (source_lang);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_department_glossary_entries_target_lang' AND object_id = OBJECT_ID(N'translation.department_glossary_entries'))
    CREATE INDEX IX_department_glossary_entries_target_lang ON translation.department_glossary_entries (target_lang);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_department_glossary_entries_status' AND object_id = OBJECT_ID(N'translation.department_glossary_entries'))
    CREATE INDEX IX_department_glossary_entries_status ON translation.department_glossary_entries (status);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_department_glossary_entries_lookup' AND object_id = OBJECT_ID(N'translation.department_glossary_entries'))
    CREATE INDEX IX_department_glossary_entries_lookup ON translation.department_glossary_entries (library_id, status, source_lang, target_lang);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_department_glossary_entries_term' AND object_id = OBJECT_ID(N'translation.department_glossary_entries'))
    CREATE INDEX IX_department_glossary_entries_term ON translation.department_glossary_entries (library_id, source_lang, target_lang, source_term);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_memory_entries_source_hash' AND object_id = OBJECT_ID(N'translation.translation_memory_entries'))
    CREATE INDEX IX_translation_memory_entries_source_hash ON translation.translation_memory_entries (source_hash);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_memory_entries_source_lang' AND object_id = OBJECT_ID(N'translation.translation_memory_entries'))
    CREATE INDEX IX_translation_memory_entries_source_lang ON translation.translation_memory_entries (source_lang);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_memory_entries_target_lang' AND object_id = OBJECT_ID(N'translation.translation_memory_entries'))
    CREATE INDEX IX_translation_memory_entries_target_lang ON translation.translation_memory_entries (target_lang);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_memory_entries_document_mode' AND object_id = OBJECT_ID(N'translation.translation_memory_entries'))
    CREATE INDEX IX_translation_memory_entries_document_mode ON translation.translation_memory_entries (document_mode);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_memory_entries_status' AND object_id = OBJECT_ID(N'translation.translation_memory_entries'))
    CREATE INDEX IX_translation_memory_entries_status ON translation.translation_memory_entries (status);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_memory_entries_source_job_id' AND object_id = OBJECT_ID(N'translation.translation_memory_entries'))
    CREATE INDEX IX_translation_memory_entries_source_job_id ON translation.translation_memory_entries (source_job_id);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_memory_lookup' AND object_id = OBJECT_ID(N'translation.translation_memory_entries'))
    CREATE INDEX IX_translation_memory_lookup ON translation.translation_memory_entries (status, source_lang, target_lang, document_mode, source_hash);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_translation_memory_language_status' AND object_id = OBJECT_ID(N'translation.translation_memory_entries'))
    CREATE INDEX IX_translation_memory_language_status ON translation.translation_memory_entries (status, source_lang, target_lang);
GO
