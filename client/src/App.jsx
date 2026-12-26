import React, { useState, useEffect, useRef } from 'react';
import Markdown from './Markdown';
import {
  Folder,
  FileText,
  FileCode,
  File,
  ChevronRight,
  Home,
  FolderPlus,
  Upload,
  Copy,
  Scissors,
  ClipboardPaste,
  Edit3,
  Trash2,
  Send,
  Sparkles,
  X,
  Globe,
  MessageSquare,
  Plus,
  Link2,
  Loader2,
} from 'lucide-react';

const API_URL = 'http://127.0.0.1:8000/api';
const WELCOME = {
  role: 'assistant',
  content:
    'Select a folder or upload files on the left, then ask me anything about your documents!',
};

async function api(path, { method = 'GET', body, signal } = {}) {
  const isJson = body && !(body instanceof FormData);
  const res = await fetch(`${API_URL}${path}`, {
    method,
    signal,
    headers: isJson ? { 'Content-Type': 'application/json' } : undefined,
    body: isJson ? JSON.stringify(body) : body,
  });
  if (!res.ok) {
    const detail = await res.json().then((data) => data.detail).catch(() => null);
    const reason = typeof detail === 'string' ? `: ${detail}` : '';
    throw new Error(`${method} ${path} failed (${res.status})${reason}`);
  }
  return res.status === 204 ? null : res.json();
}

const STATUS_STYLE = {
  indexing: { color: 'var(--icon-folder)', label: 'indexing…' },
  ready: { color: '#22c55e', label: 'ready' },
  failed: { color: 'var(--danger)', label: 'failed' },
};

const nameOf = (item) => item.name ?? item.display_name;

function FileIcon({ name = '' }) {
  const ext = name.split('.').pop().toLowerCase();
  const [Icon, color] = ['py', 'js', 'jsx', 'ts', 'tsx', 'json', 'html', 'css'].includes(ext)
    ? [FileCode, 'code']
    : ['pdf', 'txt', 'md', 'docx'].includes(ext)
      ? [FileText, 'doc']
      : [File, 'default'];
  return <Icon size={16} className="shrink-0" style={{ color: `var(--icon-${color})` }} />;
}

function IconButton({ icon: Icon, title, onClick }) {
  return (
    <button
      onClick={onClick}
      title={title}
      className="p-2 rounded-lg hover:bg-[var(--bg-hover)] cursor-pointer"
    >
      <Icon size={17} />
    </button>
  );
}

function MenuButton({ icon: Icon, children, color, onClick }) {
  return (
    <button
      onClick={onClick}
      style={{ color }}
      className="w-full px-3.5 py-2 flex items-center gap-2.5 hover:bg-[var(--bg-hover)] cursor-pointer"
    >
      <Icon size={14} /> <span className="truncate">{children}</span>
    </button>
  );
}

export default function App() {
  const [path, setPath] = useState([]); // breadcrumb trail, empty = root
  const [items, setItems] = useState({ folders: [], files: [] });
  const [loading, setLoading] = useState(false);
  const [version, setVersion] = useState(0); // bump to reload
  const [menu, setMenu] = useState(null); // { x, y, type, item }
  const [clipboard, setClipboard] = useState(null); // { action, type, item }
  const [scoped, setScoped] = useState(true);
  const [prompt, setPrompt] = useState('');
  const [messages, setMessages] = useState([WELCOME]);
  const [chats, setChats] = useState([]);
  const [chatId, setChatId] = useState(null);
  const [sending, setSending] = useState(false);
  const fileInput = useRef(null);
  const folderInput = useRef(null);
  const messagesEnd = useRef(null);
  const session = useRef(0); // changes on chat switch, so late replies are ignored

  const folder = path.at(-1) ?? null;
  const folderId = folder?.id ?? null;
  const scope = scoped && folder ? folder : null;
  const isEmpty = !items.folders.length && !items.files.length;

useEffect(() => {
  const controller = new AbortController();
  const url = folderId ? `/items?folder_id=${folderId}` : '/items';
  console.log('[items] requesting', API_URL + url);
  setLoading(true);

  api(url, { signal: controller.signal })
    .then((data) => {
      console.log('[items] response', data);
      const { folders = [], files = [] } = data;
      setItems({ folders, files });
      setLoading(false);
    })
    .catch((err) => {
      if (err.name === 'AbortError') {
        console.log('[items] aborted', url);
        return;
      }
      console.error('[items] failed', url, err);
      setLoading(false);
    });

  return () => controller.abort();
}, [folderId, version]);

  // While any file is indexing, refresh the list quietly (no "Loading..." flash)
  const indexing = items.files.some((f) => f.index_status === 'indexing');
  useEffect(() => {
    if (!indexing) return undefined;
    let stale = false;
    const timer = setInterval(() => {
      api(folderId ? `/items?folder_id=${folderId}` : '/items')
        .then(({ folders = [], files = [] }) => {
          if (!stale) setItems({ folders, files });
        })
        .catch(console.error);
    }, 3000);
    return () => {
      stale = true;
      clearInterval(timer);
    };
  }, [indexing, folderId]);

  useEffect(() => {
    const close = () => setMenu(null);
    window.addEventListener('click', close);
    return () => window.removeEventListener('click', close);
  }, []);

  const loadChats = () => api('/chats').then(setChats).catch(console.error);

  useEffect(() => {
    loadChats();
  }, []);

  useEffect(() => {
    messagesEnd.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, sending]);

  const goTo = (nextPath) => {
    setPath(nextPath);
    setScoped(true);
  };

  // Runs a change, reports failures, then reloads the list
  const run = async (action) => {
    try {
      await action();
    } catch (err) {
      window.alert(err.message);
    } finally {
      setVersion((v) => v + 1);
    }
  };

  const createFolder = () => {
    const name = window.prompt('New folder name:')?.trim();
    if (name) run(() => api('/folders', { method: 'POST', body: { name, parent_id: folderId } }));
  };

  const upload = (e) => {
    const files = Array.from(e.target.files);
    e.target.value = '';
    run(async () => {
      for (const file of files) {
        const body = new FormData();
        body.append('file', file);
        if (folderId) body.append('folder_id', folderId);
        await api('/files/upload', { method: 'POST', body });
      }
    });
  };

  const rename = ({ type, item }) => {
    const name = window.prompt(`Rename ${type}:`, nameOf(item))?.trim();
    if (name && name !== nameOf(item)) {
      run(() => api(`/${type}s/${item.id}/rename`, { method: 'PATCH', body: { name } }));
    }
  };

  const remove = ({ type, item }) => {
    if (!window.confirm(`Delete "${nameOf(item)}" permanently?`)) return;
    run(async () => {
      await api(`/${type}s/${item.id}`, { method: 'DELETE' });
      if (clipboard?.type === type && clipboard.item.id === item.id) setClipboard(null);
    });
  };

  const paste = () => {
    const { action, type, item } = clipboard;
    if (type === 'folder' && path.some((p) => p.id === item.id)) {
      window.alert("A folder can't be moved into itself.");
      return;
    }
    const body = { target_folder_id: folderId };
    run(async () => {
      if (action === 'copy') {
        await api(`/files/${item.id}/copy`, { method: 'POST', body });
      } else {
        await api(`/${type}s/${item.id}/move`, { method: 'PATCH', body });
        setClipboard(null);
      }
    });
  };

  const openMenu = (e, type = 'empty', item = null) => {
    e.preventDefault();
    e.stopPropagation();
    setMenu({
      type,
      item,
      x: Math.min(e.clientX, window.innerWidth - 200),
      y: Math.min(e.clientY, window.innerHeight - 210),
    });
  };

  const copyPath = (target) => {
    const fullPath = '/' + [...path, target].map((p) => p.name).join('/');
    navigator.clipboard.writeText(fullPath).catch(() => window.alert('Could not copy the path.'));
  };

  const showChat = (id, history = []) => {
    session.current += 1;
    setChatId(id);
    setMessages(history.length ? history : [WELCOME]);
    setSending(false);
  };

  const openChat = async (id) => {
    showChat(id);
    const current = session.current;
    try {
      const history = await api(`/chats/${id}/messages`);
      if (session.current === current && history.length) setMessages(history);
    } catch (err) {
      window.alert(err.message);
    }
  };

  const deleteChat = async (e, id) => {
    e.stopPropagation();
    if (!window.confirm('Delete this chat?')) return;
    try {
      await api(`/chats/${id}`, { method: 'DELETE' });
      if (chatId === id) showChat(null);
      loadChats();
    } catch (err) {
      window.alert(err.message);
    }
  };

  const send = async (e) => {
    e.preventDefault();
    const text = prompt.trim();
    if (!text || sending) return;
    const current = session.current;
    const reply = (message) => {
      if (session.current === current) setMessages((prev) => [...prev, message]);
    };

    reply({ role: 'user', content: text });
    setPrompt('');
    setSending(true);
    try {
      const data = await api(chatId ? `/chats/send?chat_id=${chatId}` : '/chats/send', {
        method: 'POST',
        body: { question: text, folder_id: scope?.id ?? null },
      });
      if (session.current === current) setChatId(data.chat_id);
      reply(data.message);
      loadChats();
    } catch (err) {
      reply({ role: 'assistant', content: `Error: ${err.message}` });
    } finally {
      if (session.current === current) setSending(false);
    }
  };

  const renderRow = (type, item) => {
    const isCut =
      clipboard?.action === 'cut' && clipboard.type === type && clipboard.item.id === item.id;
    return (
      <div
        key={`${type}-${item.id}`}
        onDoubleClick={type === 'folder' ? () => goTo([...path, item]) : undefined}
        onContextMenu={(e) => openMenu(e, type, item)}
        className={`flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm cursor-pointer hover:bg-[var(--bg-hover)] ${isCut ? 'opacity-45' : ''}`}
      >
        {type === 'folder' ? (
          <Folder size={16} className="shrink-0" style={{ color: 'var(--icon-folder)' }} />
        ) : (
          <FileIcon name={item.display_name} />
        )}
        <span className="flex-1 truncate">{nameOf(item)}</span>
        {type === 'file' && STATUS_STYLE[item.index_status] && (
          <span
            className={`text-[11px] shrink-0 ${item.index_status === 'indexing' ? 'animate-pulse' : ''}`}
            style={{ color: STATUS_STYLE[item.index_status].color }}
          >
            {STATUS_STYLE[item.index_status].label}
          </span>
        )}
        {type === 'file' && item.size_bytes > 0 && (
          <span className="text-[11px] shrink-0" style={{ color: 'var(--text-muted)' }}>
            {Math.ceil(item.size_bytes / 1024)} KB
          </span>
        )}
      </div>
    );
  };

  const border = { borderColor: 'var(--border-subtle)' };

  return (
    <div className="flex h-screen w-screen select-none">
      {/* File explorer */}
      <aside
        className="w-[30%] min-w-[280px] max-w-[420px] flex flex-col border-r"
        style={{ ...border, backgroundColor: 'var(--bg-sidebar)' }}
      >
        <header className="h-14 px-4 flex items-center justify-between border-b" style={border}>
          <div className="flex items-center gap-2 font-semibold tracking-tight">
            <Sparkles size={18} style={{ color: 'var(--accent-primary)' }} />
            FolderMind
          </div>
          <div className="flex gap-1" style={{ color: 'var(--text-secondary)' }}>
            <IconButton icon={FolderPlus} title="New Folder" onClick={createFolder} />
            <IconButton
              icon={Upload}
              title="Upload Files"
              onClick={() => fileInput.current.click()}
            />
          </div>
        </header>

        <nav
          className="px-3 py-2 flex items-center gap-1 text-xs overflow-x-auto border-b"
          style={{ ...border, color: 'var(--text-secondary)' }}
        >
          <button
            onClick={() => goTo([])}
            className="flex items-center gap-1 shrink-0 hover:text-[var(--text-primary)] cursor-pointer"
          >
            <Home size={13} /> Home
          </button>
          {path.map((crumb, i) => (
            <React.Fragment key={crumb.id}>
              <ChevronRight size={13} className="shrink-0 opacity-50" />
              <button
                onClick={() => goTo(path.slice(0, i + 1))}
                className="truncate max-w-[100px] hover:text-[var(--text-primary)] cursor-pointer"
              >
                {crumb.name}
              </button>
            </React.Fragment>
          ))}
        </nav>

        <div onContextMenu={openMenu} className="flex-[3] min-h-0 overflow-y-auto p-2 space-y-0.5">
          {loading ? (
            <p className="text-xs p-4 text-center" style={{ color: 'var(--text-muted)' }}>
              Loading...
            </p>
          ) : isEmpty ? (
            <p
              className="h-full flex items-center justify-center text-center text-xs p-6"
              style={{ color: 'var(--text-muted)' }}
            >
              This folder is empty. Right-click here to upload files or create a folder.
            </p>
          ) : (
            <>
              {items.folders.map((f) => renderRow('folder', f))}
              {items.files.map((f) => renderRow('file', f))}
            </>
          )}
        </div>

        <section className="flex-[2] min-h-0 flex flex-col border-t" style={border}>
          <div
            className="px-3 py-2 flex items-center justify-between text-xs font-medium"
            style={{ color: 'var(--text-secondary)' }}
          >
            CHAT HISTORY
            <button
              onClick={() => showChat(null)}
              className="flex items-center gap-1 px-2 py-1 rounded-md hover:bg-[var(--bg-hover)] cursor-pointer"
              style={{ color: 'var(--accent-hover)' }}
            >
              <Plus size={13} /> New Chat
            </button>
          </div>
          <div className="flex-1 overflow-y-auto px-2 pb-2 space-y-0.5">
            {chats.length === 0 ? (
              <p className="p-3 text-center text-xs" style={{ color: 'var(--text-muted)' }}>
                No saved chats yet.
              </p>
            ) : (
              chats.map((chat) => (
                <div
                  key={chat.id}
                  onClick={() => openChat(chat.id)}
                  className={`group flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-xs cursor-pointer ${chat.id === chatId ? 'bg-[var(--bg-active)]' : 'hover:bg-[var(--bg-hover)]'}`}
                >
                  <MessageSquare size={14} className="shrink-0" />
                  <span className="flex-1 truncate">{chat.title}</span>
                  <button
                    onClick={(e) => deleteChat(e, chat.id)}
                    title="Delete Chat"
                    className="opacity-0 group-hover:opacity-100 hover:text-[var(--danger)] cursor-pointer"
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              ))
            )}
          </div>
        </section>

        <input ref={fileInput} type="file" multiple hidden onChange={upload} />
        <input ref={folderInput} type="file" webkitdirectory="" hidden onChange={upload} />
      </aside>

      {/* AI workspace */}
      <main className="flex-1 flex flex-col min-w-0" style={{ backgroundColor: 'var(--bg-chat)' }}>
        <header className="h-14 px-6 flex items-center gap-2 text-xs border-b" style={border}>
          <span style={{ color: 'var(--text-secondary)' }}>Search Scope:</span>
          <span
            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full"
            style={{
              backgroundColor: scope ? 'var(--bg-active)' : 'var(--bg-elevated)',
              color: scope ? 'var(--accent-hover)' : 'var(--text-secondary)',
            }}
          >
            {scope ? <Folder size={13} /> : <Globe size={13} />}
            {scope?.name ?? 'All Files (Global DB)'}
            {scope && (
              <button
                onClick={() => setScoped(false)}
                title="Switch to Global Search"
                className="hover:text-[var(--text-primary)] cursor-pointer"
              >
                <X size={13} />
              </button>
            )}
          </span>
        </header>

        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {messages.map((msg, i) => (
            <div
              key={i}
              className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
            >
              <div
                className="max-w-[80%] px-4 py-3 rounded-2xl text-sm leading-relaxed select-text"
                style={{
                  backgroundColor:
                    msg.role === 'user' ? 'var(--accent-primary)' : 'var(--bg-elevated)',
                  color: 'var(--text-primary)',
                }}
              >
                {msg.role === 'user' ? (
                  <div className="whitespace-pre-wrap">{msg.content}</div>
                ) : (
                  <Markdown text={msg.content} />
                )}
                {msg.sources?.length > 0 && (
                  <div
                    className="mt-2 pt-2 border-t text-[11px] flex flex-wrap gap-1.5"
                    style={{ borderColor: 'var(--border-strong)', color: 'var(--text-secondary)' }}
                  >
                    Sources:
                    {msg.sources.map((src, j) => (
                      <span key={j} className="px-2 rounded-full bg-[var(--bg-hover)]">
                        {src}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ))}
          {sending && (
            <div
              className="flex items-center gap-2 text-sm"
              style={{ color: 'var(--text-secondary)' }}
            >
              <Loader2 size={16} className="animate-spin" /> Thinking...
            </div>
          )}
          <div ref={messagesEnd} />
        </div>

        <div className="p-4">
          <form
            onSubmit={send}
            className="max-w-3xl mx-auto flex items-center gap-2 px-4 py-2.5 rounded-2xl border"
            style={{ ...border, backgroundColor: 'var(--bg-elevated)' }}
          >
            <input
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder={`Ask about ${scope?.name ?? 'all your files'}...`}
              className="flex-1 bg-transparent text-sm outline-none"
              style={{ color: 'var(--text-primary)' }}
            />
            <button
              type="submit"
              disabled={sending}
              title="Send"
              className="disabled:opacity-50 p-2 rounded-xl cursor-pointer text-white"
              style={{ backgroundColor: 'var(--accent-primary)' }}
            >
              <Send size={16} />
            </button>
          </form>
        </div>
      </main>

      {/* Right-click menu */}
      {menu && (
        <div
          className="fixed z-50 w-48 rounded-xl border shadow-2xl py-1.5 text-xs"
          style={{
            top: menu.y,
            left: menu.x,
            backgroundColor: 'var(--bg-elevated)',
            borderColor: 'var(--border-strong)',
          }}
        >
          {menu.type === 'empty' ? (
            <>
              <MenuButton icon={FolderPlus} onClick={createFolder}>
                New Folder
              </MenuButton>
              <MenuButton icon={Upload} onClick={() => fileInput.current.click()}>
                Upload Files
              </MenuButton>
              <MenuButton icon={Upload} onClick={() => folderInput.current.click()}>
                Upload Folder
              </MenuButton>
              {clipboard && (
                <MenuButton icon={ClipboardPaste} color="var(--accent-hover)" onClick={paste}>
                  Paste "{nameOf(clipboard.item)}"
                </MenuButton>
              )}
            </>
          ) : (
            <>
              {menu.type === 'folder' && (
                <MenuButton icon={Link2} onClick={() => copyPath(menu.item)}>
                  Copy Path
                </MenuButton>
              )}
              {menu.type === 'file' && (
                <MenuButton icon={Copy} onClick={() => setClipboard({ ...menu, action: 'copy' })}>
                  Copy
                </MenuButton>
              )}
              <MenuButton icon={Scissors} onClick={() => setClipboard({ ...menu, action: 'cut' })}>
                Cut
              </MenuButton>
              <MenuButton icon={Edit3} onClick={() => rename(menu)}>
                Rename
              </MenuButton>
              <MenuButton icon={Trash2} color="var(--danger)" onClick={() => remove(menu)}>
                Delete
              </MenuButton>
            </>
          )}
        </div>
      )}
    </div>
  );
}