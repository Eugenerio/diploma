import type { Task } from "./types";

/**
 * Merge the task list a finished turn returned onto the table as it is now.
 *
 * The server computed `server` from `sent` — the table exactly as posted when
 * the turn started — so it knows nothing of what the user did to the table
 * while the agents were working. Replacing the table with it would silently
 * undo those edits. Instead the user's in-flight changes are replayed on top:
 *
 * - a row changed during the turn keeps its local version, even if the server
 *   dropped it;
 * - a row added during the turn is kept, after the server rows (and wins its
 *   id if the server happened to mint the same one);
 * - a row deleted during the turn stays deleted even if the server returns
 *   it, and no remaining row depends on it;
 * - every other row is the server's — that is how agent results, new rows and
 *   accepted deletions arrive — in the server's order.
 *
 * When nothing changed, `server` itself is returned.
 */
export function rebaseTasks(server: Task[], sent: Task[], local: Task[]): Task[] {
  const sentById = new Map(sent.map(t => [t.id, t]));
  const localIds = new Set(local.map(t => t.id));

  const deleted = new Set(sent.filter(t => !localIds.has(t.id)).map(t => t.id));
  const changed = new Map(
    local
      .filter(t => sentById.has(t.id) && userEdited(sentById.get(t.id)!, t, deleted))
      .map(t => [t.id, t]),
  );
  const added = local.filter(t => !sentById.has(t.id));

  if (deleted.size === 0 && changed.size === 0 && added.length === 0) return server;

  const addedIds = new Set(added.map(t => t.id));
  const merged = server
    .filter(t => !deleted.has(t.id) && !addedIds.has(t.id))
    .map(t => changed.get(t.id) ?? t);

  // Local rows the server list has no place for, in table order.
  const placed = new Set(merged.map(t => t.id));
  for (const t of local) {
    if (!placed.has(t.id) && (addedIds.has(t.id) || changed.has(t.id))) merged.push(t);
  }

  if (deleted.size === 0) return merged;
  return merged.map(t => (
    t.dependencies.some(d => deleted.has(d))
      ? { ...t, dependencies: t.dependencies.filter(d => !deleted.has(d)) }
      : t
  ));
}

/**
 * Whether the user changed a row through the table. Compared by content: the
 * list cells commit a fresh array on every blur, and an emptied assignee cell
 * writes `[]` where the row had no assignment at all. Deleting a row strips it
 * from its dependents' lists; that is the deletion, not an edit to them.
 */
function userEdited(before: Task, after: Task, deleted: Set<string>): boolean {
  return before.name !== after.name
    || before.duration !== after.duration
    || !sameList(before.dependencies.filter(d => !deleted.has(d)), after.dependencies)
    || !sameList(before.assigned_to ?? [], after.assigned_to ?? []);
}

function sameList(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((v, i) => v === b[i]);
}
