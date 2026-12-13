// Distribution-time inputs only. Never populate from a file beside the app,
// a command line, an environment variable or an IPC request. The reviewed
// controller and matching release digest map have not been approved yet.
type SignedRelease = Readonly<{
  version: string;
  controller: string;
  standard: string;
  adopted: string;
}>;
export const APPROVED: readonly SignedRelease[] = Object.freeze([]);
