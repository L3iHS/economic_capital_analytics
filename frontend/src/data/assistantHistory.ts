import { assistantQuestionLimit } from './assistant';
import type { AssistantContext, AssistantTurn } from './assistant';

const storageKey = 'ecap-assistant-v1';
const maxThreads = 10;
const maxTurns = 12;
type Threads = Map<string, AssistantTurn[]>;

export function threadKey(context: AssistantContext) {
  return JSON.stringify(context, Object.keys(context).sort());
}

// The original, unsuffixed chat remains readable after the update. JSON escapes
// line breaks, so the separator cannot occur inside a serialized selection.
export function newThreadKey(contextKey: string) {
  return `${contextKey}\n${crypto.randomUUID()}`;
}

export function threadsFor(threads: Threads, contextKey: string) {
  return [...threads.keys()].filter(key => key === contextKey || key.startsWith(contextKey + '\n')).reverse();
}

// Order by selection, not by response time. A slow reply belongs to the chat
// that sent the request even when the user has since started a new chat.
export function selectThread(previous: Threads, key: string) {
  const next = new Map(previous);
  next.delete(key);
  next.set(key, previous.get(key) ?? []);
  if (next.size > maxThreads) next.delete(next.keys().next().value!);
  return next;
}

export function saveReply(previous: Threads, key: string, turn: AssistantTurn) {
  const history = previous.get(key);
  if (!history) return previous;
  return new Map(previous).set(key, [...history, turn].slice(-maxTurns));
}

function validTurn(turn: AssistantTurn) {
  return typeof turn?.question === 'string' && !!turn.question.trim() && turn.question.length <= assistantQuestionLimit
    && typeof turn.reply?.answer === 'string' && !!turn.reply.answer.trim()
    && (turn.reply.mode === 'local' || turn.reply.mode === 'model' || turn.reply.mode === 'calculation')
    && (turn.reply.notice === undefined || typeof turn.reply.notice === 'string')
    && Array.isArray(turn.reply.sources) && turn.reply.sources.every(source =>
      typeof source?.label === 'string' && (source.href === undefined || typeof source.href === 'string'));
}

export function readThreads() {
  const threads = new Map<string, AssistantTurn[]>();
  try {
    const saved: unknown = JSON.parse(sessionStorage.getItem(storageKey) ?? '[]');
    if (Array.isArray(saved)) {
      for (const pair of saved.slice(-maxThreads)) {
        if (!Array.isArray(pair)) continue;
        const [key, turns] = pair;
        if (typeof key === 'string' && Array.isArray(turns) && turns.every(validTurn)) {
          threads.set(key, turns.slice(-maxTurns));
        }
      }
    }
  } catch { /* Storage may be disabled or contain an incomplete record. */ }
  return threads;
}

export function writeThreads(threads: Map<string, AssistantTurn[]>) {
  try { sessionStorage.setItem(storageKey, JSON.stringify([...threads])); }
  catch { /* Keep the in-memory chat usable when browser storage is unavailable. */ }
}
