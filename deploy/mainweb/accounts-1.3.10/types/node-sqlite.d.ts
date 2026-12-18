// Minimal ambient types for Node's built-in node:sqlite (available in Node 24,
// used by src/lib/email-store.ts). @types/node 20 predates this module.
declare module "node:sqlite" {
  type SQLInputValue = string | number | bigint | null | Uint8Array;
  type SQLOutputValue = string | number | bigint | null | Uint8Array;

  export interface StatementSync {
    run(...params: SQLInputValue[]): { changes: number | bigint; lastInsertRowid: number | bigint };
    get(...params: SQLInputValue[]): Record<string, SQLOutputValue> | undefined;
    all(...params: SQLInputValue[]): Record<string, SQLOutputValue>[];
  }

  export class DatabaseSync {
    constructor(location: string, options?: { open?: boolean; readOnly?: boolean });
    exec(sql: string): void;
    prepare(sql: string): StatementSync;
    close(): void;
  }
}
