import { inflateRawSync } from "node:zlib";
import { ExtractionError } from "./errors";

const MAX_ENTRY_BYTES = 30 * 1024 * 1024;

/** Minimal read-only ZIP reader for Office files, bounded against oversized (zip bomb) entries. */
export function openZip(buffer: Buffer) {
  const corrupt = () => new ExtractionError("The file is damaged, password protected, or not a modern Office document.");
  let end = -1;
  for (let i = buffer.length - 22; i >= Math.max(0, buffer.length - 65_557); i--) {
    if (buffer.readUInt32LE(i) === 0x06054b50) { end = i; break; }
  }
  if (end < 0) throw corrupt();
  const entries = new Map<string, { method: number; size: number; offset: number }>();
  let cursor = buffer.readUInt32LE(end + 16);
  for (let n = buffer.readUInt16LE(end + 10); n > 0; n--) {
    if (cursor + 46 > buffer.length || buffer.readUInt32LE(cursor) !== 0x02014b50) throw corrupt();
    const nameLength = buffer.readUInt16LE(cursor + 28);
    entries.set(buffer.toString("utf8", cursor + 46, cursor + 46 + nameLength), {
      method: buffer.readUInt16LE(cursor + 10),
      size: buffer.readUInt32LE(cursor + 20),
      offset: buffer.readUInt32LE(cursor + 42),
    });
    cursor += 46 + nameLength + buffer.readUInt16LE(cursor + 30) + buffer.readUInt16LE(cursor + 32);
  }
  let budget = 3 * MAX_ENTRY_BYTES;
  return {
    names: Array.from(entries.keys()),
    read(name: string): string | null {
      const entry = entries.get(name);
      if (!entry) return null;
      if (entry.offset + 30 > buffer.length) throw corrupt();
      const start = entry.offset + 30 + buffer.readUInt16LE(entry.offset + 26) + buffer.readUInt16LE(entry.offset + 28);
      const data = buffer.subarray(start, start + entry.size);
      let out: Buffer;
      try {
        if (entry.method === 0) out = data;
        else if (entry.method === 8) out = inflateRawSync(data, { maxOutputLength: MAX_ENTRY_BYTES });
        else throw corrupt();
      } catch {
        throw corrupt();
      }
      budget -= out.length;
      if (out.length > MAX_ENTRY_BYTES || budget < 0) throw new ExtractionError("The document is too large to read.");
      return out.toString("utf8");
    },
  };
}
