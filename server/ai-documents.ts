import { desc, eq } from "drizzle-orm";
import { nexusAiDocuments } from "../drizzle/schema";
import { getDb } from "./db";
import { actorSchoolId } from "./smis";

export async function listNexusAiDocuments(userId: number) {
  const db = await getDb();
  if (!db) throw new Error("DATABASE_UNAVAILABLE");
  const schoolId = await actorSchoolId(userId);
  return db
    .select()
    .from(nexusAiDocuments)
    .where(eq(nexusAiDocuments.schoolId, schoolId))
    .orderBy(desc(nexusAiDocuments.createdAt))
    .limit(100);
}
