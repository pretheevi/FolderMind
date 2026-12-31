import { useCallback, useEffect, useState } from 'react';
import { api, setRole, SIGNED_OUT } from './api';
import App from './App';
import LoginScreen from './LoginScreen';
import { clearDesktop, recall, remember } from './saved';
import { Message } from './ui';

// the desktop that was saved belongs to one user
function keepDesktopFor(user) {
  if (recall('owner', user.id, (value) => typeof value === 'string') !== user.id) clearDesktop();
  remember('owner', user.id);
}

// Shows the desktop only to someone who is logged in
export default function AuthGate() {
  const [status, setStatus] = useState(null); // { setup, user }
  const [error, setError] = useState('');

  const look = useCallback(() => {
    api('/auth/status')
      .then((found) => {
        if (found.user) keepDesktopFor(found.user);
        setStatus(found);
        setError('');
      })
      .catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    look();
    window.addEventListener(SIGNED_OUT, look); // a login that ran out
    return () => window.removeEventListener(SIGNED_OUT, look);
  }, [look]);

  const signedIn = (user) => {
    keepDesktopFor(user);
    setStatus({ setup: false, user });
  };

  const logOut = async () => {
    try {
      await api('/auth/logout', { method: 'POST' });
    } catch (err) {
      return setError(err.message);
    }
    clearDesktop();
    window.location.reload(); // so nothing of this user stays in the page
  };

  if (!status) return <Message error={!!error}>{error ? `FolderMind cannot reach its server. ${error}` : 'Loading…'}</Message>;
  const { setup, user } = status;
  if (user) setRole(user.role);
  if (!user) return <LoginScreen key="out" screen={setup ? 'setup' : 'login'} needsKey={status.needs_key} onDone={signedIn} />;
  if (user.must_change_password) return <LoginScreen key="password" screen="password" onDone={signedIn} onLogOut={logOut} />;
  return <App key={user.id} user={user} onLogOut={logOut} />;
}
