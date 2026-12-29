CREATE TABLE `curriculum_teachable_substrands` (
	`id` int AUTO_INCREMENT NOT NULL,
	`schoolId` int NOT NULL,
	`sourceCacheId` int NOT NULL,
	`grade` varchar(80) NOT NULL,
	`learningArea` varchar(140) NOT NULL,
	`strandCode` varchar(40),
	`strandName` varchar(255) NOT NULL,
	`subStrandCode` varchar(40),
	`subStrandName` varchar(255) NOT NULL,
	`officialLessonAllocation` int NOT NULL,
	`sourceDocument` varchar(255) NOT NULL,
	`sourcePage` varchar(80),
	`curriculumVersion` varchar(180) NOT NULL,
	`status` enum('pending_review','verified','rejected') NOT NULL DEFAULT 'pending_review',
	`version` int NOT NULL DEFAULT 1,
	`reviewNotes` text,
	`createdAt` timestamp NOT NULL DEFAULT (now()),
	`updatedAt` timestamp NOT NULL DEFAULT (now()) ON UPDATE CURRENT_TIMESTAMP,
	CONSTRAINT `curriculum_teachable_substrands_id` PRIMARY KEY(`id`),
	CONSTRAINT `curriculum_teachable_substrand_source_unique` UNIQUE(`schoolId`,`sourceCacheId`,`subStrandName`,`version`)
);
--> statement-breakpoint
CREATE TABLE `curriculum_teachable_unit_experiences` (
	`id` int AUTO_INCREMENT NOT NULL,
	`unitId` int NOT NULL,
	`sourceIndex` int NOT NULL,
	`officialText` text NOT NULL,
	`instructionalImplication` text NOT NULL,
	`sourceReference` varchar(180),
	CONSTRAINT `curriculum_teachable_unit_experiences_id` PRIMARY KEY(`id`)
);
--> statement-breakpoint
CREATE TABLE `curriculum_teachable_unit_inquiries` (
	`id` int AUTO_INCREMENT NOT NULL,
	`unitId` int NOT NULL,
	`sourceIndex` int NOT NULL,
	`officialText` text NOT NULL,
	`sourceReference` varchar(180),
	CONSTRAINT `curriculum_teachable_unit_inquiries_id` PRIMARY KEY(`id`)
);
--> statement-breakpoint
CREATE TABLE `curriculum_teachable_unit_outcomes` (
	`id` int AUTO_INCREMENT NOT NULL,
	`unitId` int NOT NULL,
	`sourceIndex` int NOT NULL,
	`officialText` text NOT NULL,
	`sourceReference` varchar(180),
	CONSTRAINT `curriculum_teachable_unit_outcomes_id` PRIMARY KEY(`id`)
);
--> statement-breakpoint
CREATE TABLE `curriculum_teachable_units` (
	`id` int AUTO_INCREMENT NOT NULL,
	`teachableSubstrandId` int NOT NULL,
	`sequenceNumber` int NOT NULL,
	`title` varchar(255) NOT NULL,
	`contentFocus` text NOT NULL,
	`expectedKnowledge` text NOT NULL,
	`expectedSkills` text NOT NULL,
	`competencies` text NOT NULL,
	`outcomeCoverage` text NOT NULL,
	`experienceCoverage` text NOT NULL,
	`inquiryCoverage` text NOT NULL,
	`validationStatus` enum('pending_review','verified','failed') NOT NULL DEFAULT 'pending_review',
	`reviewNotes` text,
	`createdAt` timestamp NOT NULL DEFAULT (now()),
	`updatedAt` timestamp NOT NULL DEFAULT (now()) ON UPDATE CURRENT_TIMESTAMP,
	CONSTRAINT `curriculum_teachable_units_id` PRIMARY KEY(`id`),
	CONSTRAINT `curriculum_teachable_unit_sequence_unique` UNIQUE(`teachableSubstrandId`,`sequenceNumber`)
);
--> statement-breakpoint
CREATE INDEX `curriculum_teachable_substrand_lookup_idx` ON `curriculum_teachable_substrands` (`schoolId`,`grade`,`learningArea`,`strandName`,`subStrandName`);--> statement-breakpoint
CREATE INDEX `curriculum_teachable_unit_status_idx` ON `curriculum_teachable_units` (`teachableSubstrandId`,`validationStatus`);