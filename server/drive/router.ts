import { TRPCError } from "@trpc/server";
import { z } from "zod";
import { router, type protectedProcedure } from "../_core/trpc";
import { actorSchoolId } from "../smis";
import { GRADES, LEARNING_AREAS } from "./classify";
import { DriveError } from "./errors";
import { getDriveService, missingDriveSettings } from "./runtime";
import type { Actor, DriveService } from "./service";

const id = z.number().int().positive();
const driveId = z.string().regex(/^[A-Za-z0-9_-]{1,128}$/);

/** `procedure` must already enforce sign-in and the ai.access permission. */
export function buildDriveRouter(procedure: typeof protectedProcedure) {
  async function run<T>(userId: number, action: (service: DriveService, actor: Actor) => Promise<T>): Promise<T> {
    try {
      return await action(getDriveService(), { userId, schoolId: await actorSchoolId(userId) });
    } catch (error) {
      if (error instanceof DriveError) throw new TRPCError({ code: "BAD_REQUEST", message: error.message });
      throw error;
    }
  }
  return router({
    options: procedure.query(() => ({ missingSettings: missingDriveSettings(), grades: GRADES, learningAreas: LEARNING_AREAS })),
    status: procedure.query(({ ctx }) => run(ctx.user.id, (s, a) => s.status(a))),
    disconnect: procedure.mutation(({ ctx }) => run(ctx.user.id, (s, a) => s.disconnect(a))),
    browse: procedure.input(z.object({ location: z.union([z.enum(["root", "sharedWithMe", "sharedDrives"]), driveId]) })).query(({ ctx, input }) => run(ctx.user.id, (s, a) => s.browse(a, input.location))),
    addSource: procedure.input(z.object({ driveFileId: driveId })).mutation(({ ctx, input }) => run(ctx.user.id, (s, a) => s.addSource(a, input.driveFileId))),
    removeSource: procedure.input(z.object({ sourceId: id })).mutation(({ ctx, input }) => run(ctx.user.id, (s, a) => s.removeSource(a, input.sourceId))),
    setSharing: procedure.input(z.object({ sourceId: id, sharedWithSchool: z.boolean() })).mutation(({ ctx, input }) => run(ctx.user.id, (s, a) => s.setSharing(a, input.sourceId, input.sharedWithSchool))),
    sync: procedure.input(z.object({ sourceId: id, skip: z.array(driveId).max(500).optional() })).mutation(({ ctx, input }) => run(ctx.user.id, (s, a) => s.sync(a, input.sourceId, { skip: input.skip }))),
    documents: procedure.query(({ ctx }) => run(ctx.user.id, (s, a) => s.documents(a))),
    setClassification: procedure.input(z.object({ documentId: id, grade: z.string().max(20).nullable(), learningArea: z.string().max(80).nullable() })).mutation(({ ctx, input }) => run(ctx.user.id, (s, a) => s.setClassification(a, input.documentId, input.grade, input.learningArea))),
    retrieve: procedure.input(z.object({ grade: z.string().min(1).max(20), learningArea: z.string().min(1).max(80), query: z.string().max(200).optional() })).query(({ ctx, input }) => run(ctx.user.id, (s, a) => s.retrieve(a, { grade: input.grade, learningArea: input.learningArea, query: input.query }))),
    readDocument: procedure.input(z.object({ documentId: id, fromPage: z.number().int().min(1).default(1) })).query(({ ctx, input }) => run(ctx.user.id, (s, a) => s.readDocument(a, input.documentId, input.fromPage))),
  });
}
