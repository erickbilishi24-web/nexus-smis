CREATE TABLE `curriculum_cache` (
	`id` int AUTO_INCREMENT NOT NULL,
	`schoolId` int NOT NULL,
	`uploadedByUserId` int NOT NULL,
	`archiveFileName` varchar(255) NOT NULL,
	`archiveStorageKey` varchar(500) NOT NULL,
	`archiveStorageUrl` varchar(700) NOT NULL,
	`archiveSha256` varchar(64) NOT NULL,
	`relativePath` varchar(500) NOT NULL,
	`grade` varchar(80),
	`learningArea` varchar(140),
	`sourceDocument` varchar(255) NOT NULL,
	`sourceUrl` varchar(500) NOT NULL,
	`readerUrl` varchar(500) NOT NULL,
	`version` varchar(180) NOT NULL,
	`section` varchar(255) NOT NULL,
	`contentText` longtext NOT NULL,
	`createdAt` timestamp NOT NULL DEFAULT (now()),
	CONSTRAINT `curriculum_cache_id` PRIMARY KEY(`id`)
);
--> statement-breakpoint
CREATE INDEX `curriculum_cache_scope_idx` ON `curriculum_cache` (`schoolId`,`grade`,`learningArea`);--> statement-breakpoint
CREATE INDEX `curriculum_cache_hash_idx` ON `curriculum_cache` (`schoolId`,`archiveSha256`);