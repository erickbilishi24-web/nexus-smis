CREATE TABLE `curriculum_approval_history` (
	`id` int AUTO_INCREMENT NOT NULL,
	`schoolId` int NOT NULL,
	`teachableSubstrandId` int NOT NULL,
	`actedByUserId` int NOT NULL,
	`action` enum('submitted','approved','rejected','regenerated','edited') NOT NULL,
	`fromStatus` varchar(40),
	`toStatus` varchar(40) NOT NULL,
	`reviewNotes` text,
	`createdAt` timestamp NOT NULL DEFAULT (now()),
	CONSTRAINT `curriculum_approval_history_id` PRIMARY KEY(`id`)
);
--> statement-breakpoint
CREATE TABLE `curriculum_processing_runs` (
	`id` int AUTO_INCREMENT NOT NULL,
	`schoolId` int NOT NULL,
	`startedByUserId` int NOT NULL,
	`sourceCacheId` int,
	`requestedGrade` varchar(80),
	`requestedLearningArea` varchar(140),
	`status` enum('queued','running','paused','completed','failed') NOT NULL DEFAULT 'queued',
	`totalRecords` int NOT NULL DEFAULT 0,
	`processedRecords` int NOT NULL DEFAULT 0,
	`completedRecords` int NOT NULL DEFAULT 0,
	`pendingReviewRecords` int NOT NULL DEFAULT 0,
	`failedRecords` int NOT NULL DEFAULT 0,
	`lastCursor` varchar(180),
	`errorMessage` text,
	`createdAt` timestamp NOT NULL DEFAULT (now()),
	`updatedAt` timestamp NOT NULL DEFAULT (now()) ON UPDATE CURRENT_TIMESTAMP,
	CONSTRAINT `curriculum_processing_runs_id` PRIMARY KEY(`id`)
);
--> statement-breakpoint
CREATE TABLE `curriculum_validation_results` (
	`id` int AUTO_INCREMENT NOT NULL,
	`schoolId` int NOT NULL,
	`teachableSubstrandId` int NOT NULL,
	`checkCode` varchar(60) NOT NULL,
	`passed` boolean NOT NULL,
	`actualValue` text,
	`expectedValue` text,
	`details` text,
	`checkedAt` timestamp NOT NULL DEFAULT (now()),
	CONSTRAINT `curriculum_validation_results_id` PRIMARY KEY(`id`)
);
--> statement-breakpoint
CREATE INDEX `curriculum_approval_lookup_idx` ON `curriculum_approval_history` (`schoolId`,`teachableSubstrandId`,`createdAt`);--> statement-breakpoint
CREATE INDEX `curriculum_processing_run_scope_idx` ON `curriculum_processing_runs` (`schoolId`,`status`,`updatedAt`);--> statement-breakpoint
CREATE INDEX `curriculum_validation_lookup_idx` ON `curriculum_validation_results` (`schoolId`,`teachableSubstrandId`,`checkCode`);