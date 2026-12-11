import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
import { ArrowRight, ArrowUp, ChevronRight, LoaderCircle, Sparkles, X } from 'lucide-react';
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

function SourceDocument({ url, label }: { url: string; label: string }) {
  const [expanded, setExpanded] = useState(false);
  const [text, setText] = useState<string>();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!expanded || text !== undefined) return;
    const controller = new AbortController();
    fetch(url, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]) })
      .then((response) => {
        if (!response.ok) throw new Error();
        return response.text();
      })
      .then((body) => {
        if (controller.signal.aborted) return;
        const title = `${label}\n\n`;
        setText(body.startsWith(title) ? body.slice(title.length) : body);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [expanded, label, text, url]);

  return <details onToggle={(event) => {
    const isOpen = event.currentTarget.open;
    if (!isOpen) setFailed(false);
    setExpanded(isOpen);
  }}>
    <summary><ChevronRight size={13} aria-hidden="true" />{label}</summary>
    {text !== undefined ? <p className={s.sourceText}>{text}</p>
      : failed ? <p role="alert">Не удалось открыть методичку.</p> : <p role="status">Загружаем методичку…</p>}
  </details>;
}

function Sources({ reply, onNavigate }: Pick<AssistantTurn, 'reply'> & { onNavigate: (href: string) => void }) {
  if (reply.mode !== 'local' && !reply.sources.length) return null;
  return <div className={s.references}>
    {reply.mode === 'local' && <p className={s.mode}>Справка по данным и методике</p>}
    {reply.sources.length > 0 && <ul role="list" aria-label="Источники ответа">
      {reply.sources.map(({ label, href }, index) => {
        const url = sourceLink(href);
        return <li key={index}>{url?.startsWith('/api/') ? <SourceDocument url={url} label={label} />
          : url ? <a href={url} onClick={(event) => {
            if (!event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey) onNavigate(url);
          }}>{label}</a> : label}</li>;
      })}
    </ul>}
  </div>;
}

function Conversation({ open, classic, context, history, onSave, onNavigate }: {
  open: boolean; classic: boolean; context: AssistantContext; history: AssistantTurn[]; onSave: (history: AssistantTurn[]) => void;
  onNavigate: (href: string) => void;
}) {
  const [draft, setDraft] = useState('');
  const [pending, setPending] = useState('');
  const [error, setError] = useState('');
  const [newReply, setNewReply] = useState<AssistantTurn['reply'] | null>(null);
  const active = useRef<AbortController>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const transcript = useRef<HTMLDivElement>(null);
  const lastAnswer = useRef<HTMLDivElement>(null);
  const followLatest = useRef(true);

  useEffect(() => {
    if (open) return () => {
      active.current?.abort();
      setNewReply(null);
    };
  }, [open]);
  useLayoutEffect(() => {
    const log = transcript.current;
    if (!open || !log || !followLatest.current) return;
    const answer = lastAnswer.current;
    if (!pending && !error && answer && answer.offsetHeight > log.clientHeight) {
      log.scrollTop += answer.getBoundingClientRect().top - log.getBoundingClientRect().top;
    } else {
      log.scrollTop = log.scrollHeight;
    }
  }, [open, history, pending, error]);

  useEffect(() => {
    const log = transcript.current;
    if (!open || !log) return;
    const observer = new ResizeObserver(() => {
      if (followLatest.current) log.scrollTop = log.scrollHeight;
    });
    observer.observe(log);
    return () => observer.disconnect();
  }, [open]);

  async function send(question: string) {
    const text = question.trim();
    if (!open || !text || active.current) return;
    const request = new AbortController();
    active.current = request;
    followLatest.current = true;
    setDraft('');
    setError('');
    setPending(text);

    try {
      const timeout = AbortSignal.timeout(125_000);
      const reply = await askAssistant(context, history, text, AbortSignal.any([request.signal, timeout]));
      if (!request.signal.aborted) {
        setNewReply(reply);
        onSave([...history.slice(-11), { question: text, reply }]);
      }
    } catch (reason) {
      if (!request.signal.aborted) {
        setDraft((current) => current || text);
        setError(reason instanceof DOMException && reason.name === 'TimeoutError'
          ? 'Ответ занимает слишком много времени. Попробуйте ещё раз.'
          : 'Не удалось получить ответ. Попробуйте ещё раз.');
      }
    } finally {
      active.current = null;
      setPending('');
    }
  }

  function onComposerKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    void send(draft);
  }

  return <>
    <div ref={transcript} className={s.transcript} role="log" aria-label="Переписка с помощником"
      onScroll={(event) => {
        const log = event.currentTarget;
        followLatest.current = log.scrollHeight - log.scrollTop - log.clientHeight < 32;
      }}>
      {!history.length && !pending && <div className={s.prompts}>
        {questions[context.view].map((question) => <button key={question} type="button"
          onClick={() => { void send(question); }}>{question}<ArrowRight size={14} aria-hidden="true" /></button>)}
      </div>}
      {history.map(({ question, reply }, index) => <div key={index} className={s.turn}>
        <div className={s.question}><span className={s.srOnly}>Вы. </span>{question}</div>
        <div ref={index === history.length - 1 ? lastAnswer : undefined}
          className={`${s.answer} ${newReply === reply && open ? s.newReply : ''}`}
          onAnimationEnd={newReply === reply ? (event) => {
            if (!event.nativeEvent.pseudoElement) setNewReply(null);
          } : undefined}>
          <span className={s.sender}>Помощник</span>
          <p>{reply.answer}</p>
          <Sources reply={reply} onNavigate={onNavigate} />
        </div>
      </div>)}
      {pending && <div className={s.turn}>
        <div className={`${s.question} ${s.newQuestion}`}><span className={s.srOnly}>Вы. </span>{pending}</div>
        {classic ? <p className={s.pending} role="status"><LoaderCircle size={15} aria-hidden="true" />Готовлю ответ…</p>
          : <div className={s.pending} role="status">
          <span className={s.srOnly}>Помощник готовит ответ</span>
          <span className={s.typingDots} aria-hidden="true"><i /><i /><i /></span>
        </div>}
      </div>}
      {error && <p className={s.error} role="alert">{error}</p>}
    </div>
    <form className={s.composer} onSubmit={(event) => {
      event.preventDefault();
      composer.current?.focus({ preventScroll: true });
      void send(draft);
    }}>
      <div className={s.inputSurface}>
        <div className={s.inputArea} data-draft={draft}>
          <textarea ref={composer} aria-label="Вопрос помощнику" placeholder="Спросите о расчёте" rows={1}
            maxLength={assistantQuestionLimit} enterKeyHint="send"
            value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={onComposerKey} />
        </div>
        <button type="submit" aria-label="Отправить вопрос" title="Отправить вопрос" disabled={Boolean(pending) || !draft.trim()}>
          <ArrowUp size={18} strokeWidth={2} aria-hidden="true" />
        </button>
      </div>
    </form>
  </>;
}

export default function AssistantPanel({ open, classic = false, onClose, context, caption, onNavigate }: {
  open: boolean; classic?: boolean; onClose: () => void; context: AssistantContext; caption: string; onNavigate: (href: string) => void;
}) {
  const panel = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [threads, setThreads] = useState<Map<string, AssistantTurn[]>>(() => new Map());
  const contextKey = JSON.stringify(context);
  const history = threads.get(contextKey) ?? [];

  useLayoutEffect(() => {
    const dialog = panel.current;
    if (!open || !dialog) return;
    const mobile = window.matchMedia('(max-width: 640px)');
    const show = () => {
      const focused = document.activeElement;
      const target = focused instanceof HTMLElement && dialog.contains(focused) ? focused : heading.current;
      if (dialog.open) dialog.close();
      if (mobile.matches) dialog.showModal();
      else dialog.show();
      target?.focus({ preventScroll: true });
    };
    show();
    mobile.addEventListener('change', show);
    function escape(event: globalThis.KeyboardEvent) {
      if (event.key === 'Escape' && !event.defaultPrevented) {
        event.preventDefault();
        onClose();
      }
    }
    window.addEventListener('keydown', escape);
    return () => {
      window.removeEventListener('keydown', escape);
      mobile.removeEventListener('change', show);
      dialog.close();
    };
  }, [open, onClose]);

  useLayoutEffect(() => {
    const dialog = panel.current;
    const viewport = window.visualViewport;
    if (!open || !dialog || !viewport) return;
    // The keyboard can cover part of the layout viewport without changing 100dvh.
    const fitViewport = () => {
      if (viewport.scale !== 1) return;
      dialog.style.setProperty('--assistant-viewport-top', `${viewport.offsetTop}px`);
      dialog.style.setProperty('--assistant-viewport-height', `${viewport.height}px`);
    };
    fitViewport();
    viewport.addEventListener('resize', fitViewport);
    viewport.addEventListener('scroll', fitViewport);
    return () => {
      viewport.removeEventListener('resize', fitViewport);
      viewport.removeEventListener('scroll', fitViewport);
    };
  }, [open]);

  function save(turns: AssistantTurn[]) {
    setThreads((previous) => {
      const next = new Map(previous);
      next.delete(contextKey);
      next.set(contextKey, turns);
      if (next.size > 10) next.delete(next.keys().next().value!);
      return next;
    });
  }

  return <dialog className={s.panel} id="dashboard-assistant" aria-labelledby="assistant-title" data-classic={classic}
    inert={!open} ref={panel} onCancel={(event) => { event.preventDefault(); onClose(); }}>
    <header className={s.header}>
      <h2 id="assistant-title" ref={heading} tabIndex={-1}>Помощник</h2>
      {classic ? <button type="button" className={s.close} onClick={onClose} aria-label="Закрыть помощника" title="Закрыть помощника">
        <X size={18} aria-hidden="true" />
      </button> : <button type="button" className={s.mobileToggle} onClick={onClose}
        aria-label="Закрыть помощника" aria-expanded="true" aria-controls="dashboard-assistant">
        <Sparkles size={15} aria-hidden="true" />Помощник
      </button>}
    </header>
    {classic && caption && <p className={s.context}>{caption}</p>}
    <Conversation key={contextKey} open={open} classic={classic} context={context} history={history} onSave={save} onNavigate={onNavigate} />
  </dialog>;
}
