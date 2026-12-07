import { useEffect, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
import { ArrowRight, LoaderCircle, Send, X } from 'lucide-react';
import { askAssistant, assistantQuestionLimit, sourceLink } from './data/assistant';
import type { AssistantContext, AssistantTurn, AssistantView } from './data/assistant';
import s from './AssistantPanel.module.css';

const questions: Record<AssistantView, readonly string[]> = {
  overview: ['Что изменилось между датами?', 'Чем PV отличается от dNPV?'],
  factors: ['Какой фактор дал основной вклад?', 'Что означают взаимодействия факторов?'],
  deals: ['Как читать график платежей?', 'Какие сделки сильнее всего повлияли на результат?'],
  data: ['Какие файлы нужны для сравнения?', 'Откуда берутся кривые дисконтирования?'],
  deal: ['Какой сценарий сильнее всего меняет PV?', 'Что означает разложение изменения PV?'],
  generator: ['Что меняют параметры генератора?', 'Как воспроизвести тестовый портфель?'],
};

function Sources({ reply }: Pick<AssistantTurn, 'reply'>) {
  return <div className={s.references}>
    {reply.mode === 'local' && <p className={s.mode}>{reply.notice ?? 'Справка по данным дашборда'}</p>}
    {reply.sources.length > 0 && <ul aria-label="Источники ответа">
      {reply.sources.map(({ label, href }, index) => {
        const url = sourceLink(href);
        const document = url?.startsWith('/api/');
        return <li key={index}>{url ? <a href={url} target={document ? '_blank' : undefined}
          rel={document ? 'noreferrer' : undefined}>{label}</a> : label}</li>;
      })}
    </ul>}
  </div>;
}

function Conversation({ context, history, onSave }: {
  context: AssistantContext; history: AssistantTurn[]; onSave: (history: AssistantTurn[]) => void;
}) {
  const [draft, setDraft] = useState('');
  const [pending, setPending] = useState('');
  const [error, setError] = useState('');
  const active = useRef<AbortController>(null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => { bottom.current?.scrollIntoView({ block: 'nearest' }); }, [history, pending, error]);

  async function send(question: string) {
    const text = question.trim();
    if (!text || active.current) return;
    const request = new AbortController();
    active.current = request;
    setDraft('');
    setError('');
    setPending(text);

    try {
      const timeout = AbortSignal.timeout(125_000);
      const reply = await askAssistant(context, history, text, AbortSignal.any([request.signal, timeout]));
      if (!request.signal.aborted) onSave([...history.slice(-11), { question: text, reply }]);
    } catch (reason) {
      if (!request.signal.aborted) {
        setDraft(text);
        setError(reason instanceof DOMException && reason.name === 'TimeoutError'
          ? 'Ответ занимает слишком много времени. Попробуйте ещё раз.'
          : reason instanceof Error ? reason.message : 'Не удалось получить ответ. Попробуйте ещё раз.');
      }
    } finally {
      active.current = null;
      if (!request.signal.aborted) setPending('');
    }
  }

  function onComposerKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    void send(draft);
  }

  return <>
    <div className={s.transcript} role="log" aria-label="Переписка с помощником">
      {!history.length && !pending && <div className={s.prompts}>
        {questions[context.view].map((question) => <button key={question} type="button"
          onClick={() => { void send(question); }}>{question}<ArrowRight size={14} aria-hidden="true" /></button>)}
      </div>}
      {history.map(({ question, reply }, index) => <div key={index} className={s.turn}>
        <div className={s.question}><span className={s.srOnly}>Вы. </span>{question}</div>
        <div className={s.answer}><span className={s.srOnly}>Помощник. </span>
          <p>{reply.answer}</p>
          <Sources reply={reply} />
        </div>
      </div>)}
      {pending && <div className={s.turn}>
        <div className={s.question}><span className={s.srOnly}>Вы. </span>{pending}</div>
        <p className={s.pending}><LoaderCircle size={15} aria-hidden="true" />Готовлю ответ…</p>
      </div>}
      {error && <p className={s.error} role="alert">{error}</p>}
      <div ref={bottom} />
    </div>
    <form className={s.composer} onSubmit={(event) => { event.preventDefault(); void send(draft); }}>
      <textarea aria-label="Вопрос помощнику" placeholder="Спросите о расчёте" rows={2} maxLength={assistantQuestionLimit}
        value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={onComposerKey}
        readOnly={Boolean(pending)} />
      <button aria-label="Отправить вопрос" title="Отправить вопрос" disabled={Boolean(pending) || !draft.trim()}>
        <Send size={17} aria-hidden="true" />
      </button>
    </form>
  </>;
}

export default function AssistantPanel({ open, onClose, context, caption }: {
  open: boolean; onClose: () => void; context: AssistantContext; caption: string;
}) {
  const panel = useRef<HTMLDialogElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const [threads, setThreads] = useState<Map<string, AssistantTurn[]>>(() => new Map());
  const contextKey = JSON.stringify(context);
  const history = threads.get(contextKey) ?? [];

  useEffect(() => {
    const dialog = panel.current;
    if (!open || !dialog) return;
    if (window.matchMedia('(max-width: 640px)').matches) dialog.showModal();
    else dialog.show();
    closeButton.current?.focus({ preventScroll: true });
    function escape(event: globalThis.KeyboardEvent) {
      if (event.key === 'Escape' && !event.defaultPrevented) {
        event.preventDefault();
        onClose();
      }
    }
    window.addEventListener('keydown', escape);
    return () => {
      window.removeEventListener('keydown', escape);
      dialog.close();
    };
  }, [open, onClose]);

  function save(turns: AssistantTurn[]) {
    setThreads((previous) => {
      const next = new Map(previous);
      next.delete(contextKey);
      next.set(contextKey, turns);
      if (next.size > 10) next.delete(next.keys().next().value!);
      return next;
    });
  }

  return <dialog className={s.panel} id="dashboard-assistant" aria-labelledby="assistant-title"
    ref={panel} onCancel={(event) => { event.preventDefault(); onClose(); }}>
    <header className={s.header}>
      <div>
        <h2 id="assistant-title">Помощник</h2>
        <p>{caption}</p>
      </div>
      <button type="button" ref={closeButton} onClick={onClose} aria-label="Закрыть помощника" title="Закрыть помощника">
        <X size={18} aria-hidden="true" />
      </button>
    </header>
    {open && <Conversation key={contextKey} context={context} history={history} onSave={save} />}
  </dialog>;
}
