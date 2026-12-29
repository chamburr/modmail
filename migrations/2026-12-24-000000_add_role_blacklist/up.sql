ALTER TABLE data ADD COLUMN blacklistrole bigint[] NOT NULL DEFAULT '{}';
ALTER TABLE data ADD COLUMN blocktimeout boolean NOT NULL DEFAULT false;
