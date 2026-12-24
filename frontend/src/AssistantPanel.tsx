import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
import { ArrowRight, ArrowUp, ChevronRight, History, LoaderCircle, SquarePen, X } from 'lucide-react';
import { askAssistant, assistantQuestionLimit, sourceLink } from './data/assistant';
import type { AssistantContext, AssistantReply, AssistantTurn, AssistantView } from './data/assistant';
import { newThreadKey, readThreads, saveReply, selectThread, threadKey, threadsFor, writeThreads } from './data/assistantHistory';
import s from './AssistantPanel.module.css';

const questions: Record<AssistantView, readonly string[]> = {
  overview: ['Что изменилось между датами?', 'Чем PV отличается от dNPV?'],
  factors: ['Какой фактор дал основной вклад?', 'Что означают взаимодействия факторов?'],
  deals: ['Как читать график платежей?', 'Какие сделки сильнее всего повлияли на результат?'],
  data: ['Какие файлы нужны для сравнения?', 'Откуда берутся кривые дисконтирования?'],
  generator: ['Что меняют параметры генератора?', 'Как воспроизвести тестовый портфель?'],
};

const replyLabels: Record<AssistantReply['mode'], string> = {
  calculation: 'По данным расчёта',
  model: 'Ответ ИИ',
  local: 'Справка',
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
  if (!reply.sources.length) return null;
  return <div className={s.references}>
    <ul role="list" aria-label="Источники ответа">
      {reply.sources.map(({ label, href }) => {
        const url = sourceLink(href);
        return <li key={`${href}:${label}`}>{url?.startsWith('/api/') ? <SourceDocument url={url} label={label} />
          : url ? <a href={url} onClick={(event) => {
            if (!event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey) onNavigate(url);
          }}>{label}</a> : label}</li>;
      })}
    </ul>
  </div>;
}

function Conversation({ open, classic, prompts, history, pending, onAsk, onNavigate }: {
  open: boolean; classic: boolean; prompts: readonly string[]; history: AssistantTurn[]; pending?: string;
  onAsk: (question: string) => Promise<AssistantTurn['reply']>;
  onNavigate: (href: string) => void;
}) {
  const [draft, setDraft] = useState('');
  const [error, setError] = useState('');
  const [newReply, setNewReply] = useState<AssistantTurn['reply'] | null>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const transcript = useRef<HTMLDivElement>(null);
  const lastAnswer = useRef<HTMLDivElement>(null);
  const followLatest = useRef(true);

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
    if (!open || !text || pending) return;
    followLatest.current = true;
    setDraft('');
    setError('');
    try {
      setNewReply(await onAsk(text));
    } catch (reason) {
      setDraft((current) => current || text);
      setError(reason instanceof DOMException && reason.name === 'TimeoutError'
        ? 'Ответ занимает слишком много времени. Попробуйте ещё раз.'
        : 'Не удалось получить ответ. Попробуйте ещё раз.');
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
        {prompts.map((question) => <button key={question} type="button"
          onClick={() => { void send(question); }}>{question}<ArrowRight size={14} aria-hidden="true" /></button>)}
      </div>}
      {history.map(({ question, reply }, index) => <div key={index} className={s.turn}>
        <div className={s.question}><span className={s.srOnly}>Вы. </span>{question}</div>
        <div ref={index === history.length - 1 ? lastAnswer : undefined}
          className={`${s.answer} ${newReply === reply && open ? s.newReply : ''}`}
          onAnimationEnd={newReply === reply ? (event) => {
            if (!event.nativeEvent.pseudoElement) setNewReply(null);
          } : undefined}>
          <span className={s.sender}>Помощник <span className={s.mode}>{replyLabels[reply.mode]}</span></span>
          <p>{reply.answer}</p>
          {reply.notice && <p className={s.notice}>{reply.notice}</p>}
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
  const historyMenu = useRef<HTMLDetailsElement>(null);
  const [threads, setThreads] = useState(readThreads);
  const [pending, setPending] = useState(() => new Map<string, string>());
  const contextKey = threadKey(context);
  const chats = threadsFor(threads, contextKey);
  const activeKey = chats[0] ?? contextKey;
  const history = threads.get(activeKey) ?? [];
  const savedChats = chats.filter(key => threads.get(key)?.length || pending.has(key));

  function switchChat(key: string) {
    if (historyMenu.current) historyMenu.current.open = false;
    setThreads(previous => selectThread(previous, key));
    heading.current?.focus({ preventScroll: true });
  }

  function newChat() {
    const empty = chats.find(key => !threads.get(key)?.length && !pending.has(key));
    switchChat(empty ?? newThreadKey(contextKey));
  }

  useEffect(() => { writeThreads(threads); }, [threads]);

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
        if (historyMenu.current?.open) {
          historyMenu.current.open = false;
          historyMenu.current.querySelector('summary')?.focus();
          return;
        }
        onClose();
      }
    }
    function dismissHistory(event: PointerEvent) {
      const menu = historyMenu.current;
      if (menu?.open && !menu.contains(event.target as Node)) menu.open = false;
    }
    window.addEventListener('keydown', escape);
    document.addEventListener('pointerdown', dismissHistory);
    return () => {
      window.removeEventListener('keydown', escape);
      document.removeEventListener('pointerdown', dismissHistory);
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

  // Keep the initiating context even if the panel closes or the selection changes.
  async function ask(question: string) {
    setThreads(previous => selectThread(previous, activeKey));
    setPending(previous => new Map(previous).set(activeKey, question));
    try {
      const reply = await askAssistant(context, history, question, AbortSignal.timeout(125_000));
      setThreads(previous => saveReply(previous, activeKey, { question, reply }));
      return reply;
    } finally {
      setPending(previous => {
        const next = new Map(previous);
        next.delete(activeKey);
        return next;
      });
    }
  }

  return <dialog className={s.panel} id="dashboard-assistant" aria-labelledby="assistant-title" data-classic={classic}
    inert={!open} ref={panel} onCancel={(event) => { event.preventDefault(); onClose(); }}>
    <header className={s.header}>
      <h2 id="assistant-title" ref={heading} tabIndex={-1}>Помощник</h2>
      {savedChats.length > 0 && <details className={s.history} ref={historyMenu} key={contextKey}
        onBlur={event => {
          if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
        }}>
        <summary className={s.close} aria-label="История чатов" title="История чатов">
          <History size={17} aria-hidden="true" />
        </summary>
        <div className={s.chatList} role="group" aria-label="Чаты по текущему расчёту">
          <strong>Чаты по текущему экрану</strong>
          {savedChats.map(key => <button key={key} type="button" aria-current={key === activeKey}
            onClick={() => switchChat(key)}>
            <span>{threads.get(key)?.[0]?.question ?? pending.get(key)}</span>
            {pending.has(key) && <LoaderCircle size={14} aria-label="Ожидает ответа" />}
          </button>)}
        </div>
      </details>}
      <button type="button" className={s.newChat} onClick={newChat}
        disabled={!history.length && !pending.has(activeKey)} aria-label="Новый чат" title="Новый чат">
        <SquarePen size={16} aria-hidden="true" />Новый чат
      </button>
      <button type="button" className={s.close} onClick={onClose} aria-label="Закрыть помощника" title="Закрыть помощника">
        <X size={18} aria-hidden="true" />
      </button>
    </header>
    {classic && caption && <p className={s.context}>{caption}</p>}
    <Conversation key={activeKey} open={open} classic={classic} history={history}
      prompts={context.view === 'deals' && context.deal_id
        ? ['Какие факторы повлияли на эту сделку?', 'Покажи график платежей по этой сделке.']
        : questions[context.view]}
      pending={pending.get(activeKey)} onAsk={ask} onNavigate={onNavigate} />
  </dialog>;
}
