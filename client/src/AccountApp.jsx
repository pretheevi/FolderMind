import { useEffect, useState } from 'react';
import { api, formatDate } from './api';
import { Message } from './ui';

const ROLES = [['member', 'Member'], ['editor', 'Editor'], ['admin', 'Admin']];
const INPUT = 'sunken h-8 min-w-0 px-2 text-sm';
const BUTTON = 'btn h-8 px-3 text-sm cursor-pointer disabled:opacity-40';

const reason = (err) => err.detail ?? err.message;

// runs a change, says how it went and reloads the list
function useList(path) {
  const [items, setItems] = useState([]);
  const [error, setError] = useState('');
  const [version, setVersion] = useState(0);
  useEffect(() => {
    api(path).then(setItems).catch((err) => setError(reason(err)));
  }, [path, version]);
  const change = async (to, options) => {
    setError('');
    try {
      const reply = await api(to, options);
      setVersion((n) => n + 1);
      return reply ?? true;
    } catch (err) {
      setError(reason(err));
      return null;
    }
  };
  return { items, error, change };
}

function Password() {
  const [current, setCurrent] = useState('');
  const [password, setPassword] = useState('');
  const [note, setNote] = useState('');
  const submit = async (e) => {
    e.preventDefault();
    try {
      await api('/auth/password', { method: 'POST', body: { current, password } });
      setCurrent('');
      setPassword('');
      setNote('Password changed. Other logins have ended.');
    } catch (err) {
      setNote(reason(err));
    }
  };
  return (
    <form onSubmit={submit} className="flex flex-wrap items-center gap-2">
      <input type="password" required value={current} onChange={(e) => setCurrent(e.target.value)} placeholder="Current password" aria-label="Current password" autoComplete="current-password" className={INPUT} />
      <input type="password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} placeholder="New password" aria-label="New password" autoComplete="new-password" className={INPUT} />
      <button type="submit" className={BUTTON}>Change password</button>
      {note && <p role="status" className="m-0 w-full text-xs">{note}</p>}
    </form>
  );
}

function Tokens() {
  const { items, error, change } = useList('/auth/tokens');
  const [name, setName] = useState('');
  const [made, setMade] = useState(null); // shown this once
  const create = async (e) => {
    e.preventDefault();
    const reply = await change('/auth/tokens', { method: 'POST', body: { name } });
    if (reply) {
      setMade(reply);
      setName('');
    }
  };
  return (
    <>
      <p className="m-0 mb-2 text-xs text-[var(--text-2)]">For an assistant or a script. It can do what you can, except manage accounts.</p>
      <form onSubmit={create} className="flex gap-2">
        <input required maxLength={80} value={name} onChange={(e) => setName(e.target.value)} placeholder="Name, such as Claude" aria-label="Token name" className={INPUT} />
        <button type="submit" className={BUTTON}>Create token</button>
      </form>
      {made && (
        <div className="sunken mt-2 p-2 text-xs">
          <p className="m-0 mb-1">Copy it now. It is not shown again. Keep it out of chats and screenshots.</p>
          <code className="block break-all select-all">{made.token}</code>
          <div className="mt-2 flex gap-2">
            <button type="button" onClick={() => navigator.clipboard.writeText(made.token)} className={BUTTON}>Copy</button>
            <button type="button" onClick={() => setMade(null)} className={BUTTON}>Done</button>
          </div>
        </div>
      )}
      <ul className="m-0 mt-2 p-0 list-none">
        {items.map((token) => (
          <li key={token.id} className="border-t border-current/15 py-1 flex items-center gap-2 text-sm">
            <span className="mr-auto min-w-0 break-words">{token.name}</span>
            <span className="text-xs text-[var(--text-2)]">{token.last_used_at ? `used ${formatDate(token.last_used_at)}` : 'not used'}</span>
            <button type="button" onClick={() => window.confirm(`Remove the token "${token.name}"?`) && change(`/auth/tokens/${token.id}`, { method: 'DELETE' })} className={BUTTON}>Remove</button>
          </li>
        ))}
      </ul>
      {error && <Message error>{error}</Message>}
    </>
  );
}

function Users({ me }) {
  const { items, error, change } = useList('/auth/users');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState('member');
  const [resetting, setResetting] = useState('');
  const [temporary, setTemporary] = useState('');
  const create = async (e) => {
    e.preventDefault();
    if (await change('/auth/users', { method: 'POST', body: { username, password, role } })) {
      setUsername('');
      setPassword('');
    }
  };
  const update = (id, body) => change(`/auth/users/${id}`, { method: 'PATCH', body });
  const reset = async (e) => {
    e.preventDefault();
    if (await update(resetting, { password: temporary })) {
      setResetting('');
      setTemporary('');
    }
  };
  return (
    <>
      <p className="m-0 mb-2 text-xs text-[var(--text-2)]">A new user changes the temporary password when they first log in.</p>
      <form onSubmit={create} className="flex flex-wrap gap-2">
        <input required pattern="[A-Za-z0-9._\-]{2,40}" title="2 to 40 letters, digits, dots, dashes or underscores" value={username} onChange={(e) => setUsername(e.target.value)} placeholder="User name" aria-label="User name" autoComplete="off" className={INPUT} />
        <input type="password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Temporary password" aria-label="Temporary password" autoComplete="new-password" className={INPUT} />
        <select value={role} onChange={(e) => setRole(e.target.value)} aria-label="Role" className={INPUT}>
          {ROLES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
        <button type="submit" className={BUTTON}>Add user</button>
      </form>
      <ul className="m-0 mt-2 p-0 list-none">
        {items.map((user) => (
          <li key={user.id} className="border-t border-current/15 py-1.5 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <span className="mr-auto break-all">
                {user.username}
                {user.id === me.id && ' (you)'}
                {!user.active && ' · disabled'}
              </span>
              {user.id !== me.id && (
                <>
                  <select value={user.role} onChange={(e) => update(user.id, { role: e.target.value })} aria-label={`Role of ${user.username}`} className={INPUT}>
                    {ROLES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                  </select>
                  <button type="button" onClick={() => setResetting(user.id)} className={BUTTON}>Reset password</button>
                  <button type="button" onClick={() => update(user.id, { active: !user.active })} className={BUTTON}>{user.active ? 'Disable' : 'Enable'}</button>
                </>
              )}
            </div>
            {resetting === user.id && (
              <form onSubmit={reset} className="mt-1 flex gap-2">
                <input type="password" required minLength={8} value={temporary} onChange={(e) => setTemporary(e.target.value)} placeholder="Temporary password" aria-label="Temporary password" autoComplete="new-password" autoFocus className={INPUT} />
                <button type="submit" className={BUTTON}>Save</button>
                <button type="button" onClick={() => setResetting('')} className={BUTTON}>Cancel</button>
              </form>
            )}
          </li>
        ))}
      </ul>
      {error && <Message error>{error}</Message>}
    </>
  );
}

function Section({ title, children }) {
  return (
    <section className="p-3 border-b border-current/15">
      <h3 className="m-0 mb-2 text-sm font-semibold">{title}</h3>
      {children}
    </section>
  );
}

// Your password and API tokens, and for an admin the users
export default function AccountApp({ user }) {
  return (
    <div className="sunken flex-1 min-h-0 m-1 overflow-y-auto">
      <Section title={`${user.username} · ${user.role}`}>
        {user.password_reset_at && <p className="m-0 mb-2 text-xs">An admin last reset your password on {formatDate(user.password_reset_at)}.</p>}
        <Password />
      </Section>
      <Section title="API tokens"><Tokens /></Section>
      {user.role === 'admin' && <Section title="Users"><Users me={user} /></Section>}
    </div>
  );
}
