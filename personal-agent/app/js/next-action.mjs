// The home card is advisory. It does not call an API or authorize a job.
function instant(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(value)) return null;
  const time = Date.parse(value);
  return Number.isFinite(time) && new Date(time).toISOString() === value ? time : null;
}

export function localDeadlineToIso(value) {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value)) return null;
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return null;
  const pad = n => String(n).padStart(2, '0');
  const local = [String(date.getFullYear()).padStart(4, '0'), pad(date.getMonth() + 1), pad(date.getDate())].join('-') +
    'T' + [pad(date.getHours()), pad(date.getMinutes())].join(':');
  return local === value ? date.toISOString() : null;
}

export function selectNextAction(tasks, now = Date.now(), allowed = () => true) {
  if (!Array.isArray(tasks) || !Number.isFinite(now)) return null;
  // Count before filtering so a stale pending row cannot hide a completed twin.
  const counts = new Map();
  for (const task of tasks) {
    if (Number.isSafeInteger(task?.id)) counts.set(task.id, (counts.get(task.id) || 0) + 1);
  }
  const eligible = tasks.flatMap(task => {
    if (task?.state !== 'pending_approval' || task.cancelRequestedAt ||
        !Number.isSafeInteger(task.id) || task.id <= 0 || counts.get(task.id) !== 1 ||
        typeof task.title !== 'string' || !task.title.trim() || !allowed(task)) return [];
    return [{id: task.id, title: task.title.trim(), due: instant(task.payload?.dueAt)}];
  });
  eligible.sort((left, right) => {
    if (left.due === null && right.due !== null) return 1;
    if (right.due === null && left.due !== null) return -1;
    if (left.due !== right.due) return left.due - right.due;
    return left.id - right.id;
  });
  const first = eligible[0];
  if (!first) return null;
  return {
    ...first,
    reason: first.due === null ? 'deadline_unset' : first.due <= now ? 'overdue' : 'earliest_deadline'
  };
}
