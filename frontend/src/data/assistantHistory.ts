import { assistantQuestionLimit } from './assistant';
import type { AssistantContext, AssistantTurn } from './assistant';

const storageKey = 'ecap-assistant-v1';
const maxThreads = 10;
const maxTurns = 12;

export function threadKey(context: AssistantContext) {
  return JSON.stringify(context, Object.keys(context).sort());
}

export function saveReply(previous: Map<string, AssistantTurn[]>, key: string, turn: AssistantTurn) {
  const next = new Map(previous);
  const history = previous.get(key) ?? [];
  next.delete(key);
  next.set(key, [...history, turn].slice(-maxTurns));
  if (next.size > maxThreads) next.delete(next.keys().next().value!);
  return next;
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
