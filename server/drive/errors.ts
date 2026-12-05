/** A failure with a stable code that is safe to show to the signed-in user. */
export class DriveError extends Error {
  constructor(public code: string, message: string) {
    super(message);
    this.name = "DriveError";
  }
}

/** The file itself cannot be read; retrying the same version will not help. */
export class ExtractionError extends DriveError {
  constructor(message: string) {
    super("EXTRACTION_FAILED", message);
    this.name = "ExtractionError";
  }
}
