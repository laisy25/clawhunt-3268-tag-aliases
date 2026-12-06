-- 由 scripts/collect_evidence.py 从真实 PostgreSQL 库读出，非手工编写。
-- database: taxonomy3268_test

CREATE TABLE taxonomy_dictionary (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    code character varying NOT NULL,
    name character varying NOT NULL,
    aliases_version integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_by character varying DEFAULT 'system'::character varying NOT NULL,
    deleted_at timestamp with time zone,
    deleted_by character varying
);

ALTER TABLE taxonomy_dictionary ADD CONSTRAINT taxonomy_dictionary_pkey PRIMARY KEY (id);

CREATE INDEX ix_dictionary_org ON public.taxonomy_dictionary USING btree (org_id);
CREATE UNIQUE INDEX taxonomy_dictionary_pkey ON public.taxonomy_dictionary USING btree (id);
CREATE UNIQUE INDEX uq_dictionary_org_code ON public.taxonomy_dictionary USING btree (org_id, code) WHERE (deleted_at IS NULL);

CREATE TABLE taxonomy_tag (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    dictionary_id uuid NOT NULL,
    name character varying NOT NULL,
    name_norm character varying NOT NULL,
    status character varying DEFAULT 'active'::character varying NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_by character varying DEFAULT 'system'::character varying NOT NULL,
    deleted_at timestamp with time zone,
    deleted_by character varying
);

ALTER TABLE taxonomy_tag ADD CONSTRAINT ck_tag_status CHECK (((status)::text = ANY ((ARRAY['active'::character varying, 'deprecated'::character varying])::text[])));
ALTER TABLE taxonomy_tag ADD CONSTRAINT taxonomy_tag_dictionary_id_fkey FOREIGN KEY (dictionary_id) REFERENCES taxonomy_dictionary(id) ON DELETE RESTRICT;
ALTER TABLE taxonomy_tag ADD CONSTRAINT taxonomy_tag_pkey PRIMARY KEY (id);

CREATE INDEX ix_tag_dictionary ON public.taxonomy_tag USING btree (dictionary_id);
CREATE INDEX ix_tag_org ON public.taxonomy_tag USING btree (org_id);
CREATE UNIQUE INDEX taxonomy_tag_pkey ON public.taxonomy_tag USING btree (id);
CREATE UNIQUE INDEX uq_tag_dictionary_name_norm ON public.taxonomy_tag USING btree (dictionary_id, name_norm) WHERE (deleted_at IS NULL);

CREATE TABLE taxonomy_tag_alias (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    dictionary_id uuid NOT NULL,
    tag_id uuid NOT NULL,
    alias character varying NOT NULL,
    alias_norm character varying NOT NULL,
    position integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_by character varying DEFAULT 'system'::character varying NOT NULL,
    deleted_at timestamp with time zone,
    deleted_by character varying
);

ALTER TABLE taxonomy_tag_alias ADD CONSTRAINT ck_alias_position CHECK (("position" >= 0));
ALTER TABLE taxonomy_tag_alias ADD CONSTRAINT taxonomy_tag_alias_dictionary_id_fkey FOREIGN KEY (dictionary_id) REFERENCES taxonomy_dictionary(id) ON DELETE RESTRICT;
ALTER TABLE taxonomy_tag_alias ADD CONSTRAINT taxonomy_tag_alias_pkey PRIMARY KEY (id);
ALTER TABLE taxonomy_tag_alias ADD CONSTRAINT taxonomy_tag_alias_tag_id_fkey FOREIGN KEY (tag_id) REFERENCES taxonomy_tag(id) ON DELETE RESTRICT;

CREATE INDEX ix_alias_dictionary ON public.taxonomy_tag_alias USING btree (dictionary_id);
CREATE INDEX ix_alias_tag_active ON public.taxonomy_tag_alias USING btree (tag_id, "position") WHERE (deleted_at IS NULL);
CREATE UNIQUE INDEX taxonomy_tag_alias_pkey ON public.taxonomy_tag_alias USING btree (id);
CREATE UNIQUE INDEX uq_alias_tag_norm ON public.taxonomy_tag_alias USING btree (tag_id, alias_norm) WHERE (deleted_at IS NULL);

CREATE TABLE taxonomy_term (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    dictionary_id uuid NOT NULL,
    tag_id uuid NOT NULL,
    term_norm character varying NOT NULL,
    kind character varying NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_by character varying DEFAULT 'system'::character varying NOT NULL,
    deleted_at timestamp with time zone,
    deleted_by character varying
);

ALTER TABLE taxonomy_term ADD CONSTRAINT ck_term_kind CHECK (((kind)::text = ANY ((ARRAY['name'::character varying, 'alias'::character varying])::text[])));
ALTER TABLE taxonomy_term ADD CONSTRAINT taxonomy_term_dictionary_id_fkey FOREIGN KEY (dictionary_id) REFERENCES taxonomy_dictionary(id) ON DELETE RESTRICT;
ALTER TABLE taxonomy_term ADD CONSTRAINT taxonomy_term_pkey PRIMARY KEY (id);
ALTER TABLE taxonomy_term ADD CONSTRAINT taxonomy_term_tag_id_fkey FOREIGN KEY (tag_id) REFERENCES taxonomy_tag(id) ON DELETE RESTRICT;

CREATE INDEX ix_term_tag ON public.taxonomy_term USING btree (dictionary_id, tag_id);
CREATE UNIQUE INDEX taxonomy_term_pkey ON public.taxonomy_term USING btree (id);
CREATE UNIQUE INDEX uq_term_dictionary_norm ON public.taxonomy_term USING btree (dictionary_id, term_norm) WHERE (deleted_at IS NULL);

