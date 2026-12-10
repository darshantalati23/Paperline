import { beforeEach, describe, expect, it } from 'vitest';
import { clearLocalAttemptData, syncLocalDataOwner } from './localData';

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
});

describe('clearLocalAttemptData', () => {
  it('removes only paperline.* keys from both storages', () => {
    window.localStorage.setItem('paperline.queue.a1', '[]');
    window.localStorage.setItem('other.key', 'keep');
    window.sessionStorage.setItem('paperline.session.a1', 'token');
    window.sessionStorage.setItem('unrelated', 'keep');
    clearLocalAttemptData();
    expect(window.localStorage.getItem('paperline.queue.a1')).toBeNull();
    expect(window.sessionStorage.getItem('paperline.session.a1')).toBeNull();
    expect(window.localStorage.getItem('other.key')).toBe('keep');
    expect(window.sessionStorage.getItem('unrelated')).toBe('keep');
  });
});

describe('syncLocalDataOwner', () => {
  it('keeps data for the same user and clears it when another user signs in', () => {
    expect(syncLocalDataOwner(1)).toBe(false);
    window.localStorage.setItem('paperline.queue.a1', '[]');
    expect(syncLocalDataOwner(1)).toBe(false);
    expect(window.localStorage.getItem('paperline.queue.a1')).toBe('[]');
    expect(syncLocalDataOwner(2)).toBe(true);
    expect(window.localStorage.getItem('paperline.queue.a1')).toBeNull();
    expect(window.localStorage.getItem('paperline.auth.user')).toBe('2');
  });

  it('clears on sign-out', () => {
    syncLocalDataOwner(7);
    window.sessionStorage.setItem('paperline.session.x', 't');
    expect(syncLocalDataOwner(null)).toBe(true);
    expect(window.sessionStorage.getItem('paperline.session.x')).toBeNull();
    expect(window.localStorage.getItem('paperline.auth.user')).toBeNull();
  });
});
