import { useState } from 'react';
import { api } from './api';
import Icon from './Icon';

// each screen: its title, what it says, where it sends to and the text of its button
const SCREENS = {
  setup: {
    title: 'Set up FolderMind', button: 'Create account', path: '/auth/setup',
    note: 'Make the first account. It is the admin, who adds everyone else.',
  },
  login: { title: 'Log in to FolderMind', button: 'Log in', path: '/auth/login' },
  password: {
    title: 'Choose a new password', button: 'Save password', path: '/auth/password',
    note: 'An admin gave you a temporary password. Choose your own to go on.',
  },
};

function Field({ label, ...props }) {
  return (
    <label className="block text-xs">
      {label}
      <input required className="sunken mt-0.5 block w-full h-8 px-2 text-sm" {...props} />
    </label>
  );
}

// The window in front of the desktop. `onDone(user)` when the server has accepted it.
export default function LoginScreen({ screen, needsKey, onDone, onLogOut }) {
  const { title, button, path, note } = SCREENS[screen];
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [chosen, setChosen] = useState('');
  const [again, setAgain] = useState('');
  const [error, setError] = useState('');
  const [key, setKey] = useState('');
  const [busy, setBusy] = useState(false);
  const choosing = screen !== 'login'; // a new password, typed twice

  const submit = async (e) => {
    e.preventDefault();
    const fresh = screen === 'password' ? chosen : password;
    if (choosing && fresh !== again) return setError('The two passwords are not the same.');
    setBusy(true);
    setError('');
    try {
      const body = screen === 'password' ? { current: password, password: chosen } : { username, password, setup_key: key };
      onDone(await api(path, { method: 'POST', body }));
    } catch (err) {
      setError(err.detail ?? err.message);
      setBusy(false);
    }
  };

  return (
    <main className="desktop h-dvh grid place-items-center p-4">
      <section aria-labelledby="login-title" className="window w-80 max-w-full">
        <div className="titlebar">
          <Icon name="brand" />
          <h1 id="login-title" className="m-0 mr-auto text-sm font-medium">{title}</h1>
        </div>
        <form onSubmit={submit} className="p-4 flex flex-col gap-3">
          {note && <p className="m-0 text-xs leading-relaxed text-[var(--text-2)]">{note}</p>}
          {screen === 'setup' && needsKey && (
            <Field label="Setup key of the server" type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" />
          )}
          {screen !== 'password' && (
            <Field label="User name" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus />
          )}
          <Field
            label={screen === 'password' ? 'Temporary password' : 'Password'} type="password" value={password}
            onChange={(e) => setPassword(e.target.value)} autoComplete={screen === 'setup' ? 'new-password' : 'current-password'}
            minLength={screen === 'setup' ? 8 : undefined}
          />
          {screen === 'password' && (
            <Field label="New password" type="password" value={chosen} onChange={(e) => setChosen(e.target.value)} autoComplete="new-password" minLength={8} />
          )}
          {choosing && (
            <Field label="Type the new password again" type="password" value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="new-password" />
          )}
          {error && <p role="alert" className="m-0 text-xs text-[var(--danger)]">{error}</p>}
          <div className="flex justify-end gap-2">
            {onLogOut && <button type="button" onClick={onLogOut} className="btn h-8 px-3 text-sm cursor-pointer">Log out</button>}
            <button type="submit" disabled={busy} className="btn h-8 px-4 text-sm cursor-pointer disabled:opacity-40">{button}</button>
          </div>
        </form>
      </section>
    </main>
  );
}
