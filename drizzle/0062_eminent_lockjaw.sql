CREATE TABLE `nexus_drive_connections` (
	`id` int AUTO_INCREMENT NOT NULL,
	`schoolId` int NOT NULL,
	`userId` int NOT NULL,
	`googleEmail` varchar(320) NOT NULL,
	`sealedRefreshToken` text NOT NULL,
	`status` enum('active','reconnect_required') NOT NULL DEFAULT 'active',
	`createdAt` timestamp NOT NULL DEFAULT (now()),
	`updatedAt` timestamp NOT NULL DEFAULT (now()) ON UPDATE CURRENT_TIMESTAMP,
	CONSTRAINT `nexus_drive_connections_id` PRIMARY KEY(`id`),
	CONSTRAINT `drive_connection_owner_unique` UNIQUE(`schoolId`,`userId`)
);
--> statement-breakpoint
CREATE TABLE `nexus_drive_documents` (
	`id` int AUTO_INCREMENT NOT NULL,
	`sourceId` int NOT NULL,
	`schoolId` int NOT NULL,
	`ownerUserId` int NOT NULL,
	`driveFileId` varchar(128) NOT NULL,
	`name` varchar(500) NOT NULL,
	`folderPath` text NOT NULL,
	`mimeType` varchar(160) NOT NULL,
	`webViewLink` varchar(700),
	`driveModifiedAt` varchar(40),
	`fingerprint` varchar(96),
	`status` enum('pending','indexed','no_text','failed','unsupported') NOT NULL DEFAULT 'pending',
	`statusDetail` varchar(500),
	`grade` varchar(20),
	`learningArea` varchar(80),
	`manualClassification` boolean NOT NULL DEFAULT false,
	`currentRevisionId` int,
	`pageCount` int NOT NULL DEFAULT 0,
	`removed` boolean NOT NULL DEFAULT false,
	`createdAt` timestamp NOT NULL DEFAULT (now()),
	`updatedAt` timestamp NOT NULL DEFAULT (now()) ON UPDATE CURRENT_TIMESTAMP,
	CONSTRAINT `nexus_drive_documents_id` PRIMARY KEY(`id`),
	CONSTRAINT `drive_document_unique` UNIQUE(`sourceId`,`driveFileId`)
);
--> statement-breakpoint
CREATE TABLE `nexus_drive_pages` (
	`id` bigint AUTO_INCREMENT NOT NULL,
	`revisionId` int NOT NULL,
	`pageNumber` int NOT NULL,
	`locator` varchar(160) NOT NULL,
	`content` mediumtext NOT NULL,
	CONSTRAINT `nexus_drive_pages_id` PRIMARY KEY(`id`),
	CONSTRAINT `drive_page_unique` UNIQUE(`revisionId`,`pageNumber`)
);
--> statement-breakpoint
CREATE TABLE `nexus_drive_revisions` (
	`id` int AUTO_INCREMENT NOT NULL,
	`documentId` int NOT NULL,
	`fingerprint` varchar(96) NOT NULL,
	`name` varchar(500) NOT NULL,
	`driveModifiedAt` varchar(40),
	`pageCount` int NOT NULL,
	`indexedAt` timestamp NOT NULL DEFAULT (now()),
	CONSTRAINT `nexus_drive_revisions_id` PRIMARY KEY(`id`),
	CONSTRAINT `drive_revision_unique` UNIQUE(`documentId`,`fingerprint`)
);
--> statement-breakpoint
CREATE TABLE `nexus_drive_sources` (
	`id` int AUTO_INCREMENT NOT NULL,
	`connectionId` int NOT NULL,
	`schoolId` int NOT NULL,
	`userId` int NOT NULL,
	`driveFileId` varchar(128) NOT NULL,
	`name` varchar(500) NOT NULL,
	`kind` enum('folder','file') NOT NULL,
	`sharedWithSchool` boolean NOT NULL DEFAULT false,
	`lastSyncedAt` timestamp,
	CONSTRAINT `nexus_drive_sources_id` PRIMARY KEY(`id`),
	CONSTRAINT `drive_source_unique` UNIQUE(`connectionId`,`driveFileId`)
);
--> statement-breakpoint
CREATE INDEX `drive_document_school_index` ON `nexus_drive_documents` (`schoolId`,`ownerUserId`);