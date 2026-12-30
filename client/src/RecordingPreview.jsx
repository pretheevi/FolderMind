import { useEffect, useRef, useState } from 'react';
import { api, fileUrl } from './api';
import { useSaved } from './saved';
import Splitter from './Splitter';
import { Message } from './ui';

function clock(seconds) {
  const s = Math.floor(seconds);
  const two = (n) => String(n).padStart(2, '0');
  const minutes = Math.floor(s / 60);
  return minutes < 60 ? `${minutes}:${two(s % 60)}` : `${Math.floor(minutes / 60)}:${two(minutes % 60)}:${two(s % 60)}`;
}

function note(file, lines) {
  if (file.index_status === 'indexing') return 'What is said appears here when indexing finishes.';
  if (file.index_status === 'failed') return 'Indexing failed, so there is no transcript.';
  return lines ? 'No speech was found.' : 'Loading…';
}

// The sentences of a search result, as the first and the one after the last
function passage(lines, target) {
  if (!lines || target?.seconds === undefined) return [-1, -1];
  const from = lines.findLastIndex((line) => line.start_seconds <= target.seconds + 0.1);
  let to = from;
  while (to < lines.length && target.text.includes(lines[to]?.text)) to += 1;
  return [from, to];
}

// A recording, or a video when `Player` is "video", with what is said in it. Clicking a sentence plays it, and a search
// result goes to its sentence without starting the sound.
// `side` puts the sentences to the right of a video, and `captions` false hides them there.
export default function RecordingPreview({ file, target, Player = 'audio', side = false, captions = true }) {
  const [lines, setLines] = useState(null);
  const [error, setError] = useState('');
  const [sized, setSized] = useState(false);
  const [unplayable, setUnplayable] = useState(false);
  const [now, setNow] = useState(-1); // seconds
  const [captionWidth, setCaptionWidth] = useSaved('video.captionWidth', 288, Number.isFinite); // only with `side`
  const player = useRef(null);
  const list = useRef(null);
  const { id, index_status: status } = file;

  useEffect(() => {
    if (status === 'indexing') return undefined;
    const controller = new AbortController();
    api(`/files/${id}/transcript`, { signal: controller.signal })
      .then((data) => setLines(data.lines))
      .catch((err) => {
        if (!controller.signal.aborted) setError(err.message);
      });
    return () => controller.abort();
  }, [id, status]);

  // the last sentence that has started
  const current = lines ? lines.findLastIndex((line) => line.start_seconds <= now + 0.1) : -1;

  const [from, to] = passage(lines, target);

  useEffect(() => {
    if (target?.seconds === undefined || !lines) return;
    player.current.currentTime = target.seconds;
  }, [target, lines]);

  // again when the video gets its size, which moves the list
  useEffect(() => {
    if (target) list.current?.children[passage(lines, target)[0]]?.scrollIntoView({ block: 'start' });
  }, [target, lines, sized]);

  const play = (line) => {
    player.current.currentTime = line.start_seconds;
    player.current.play();
  };

  return (
    <div className={`h-full min-h-0 flex ${side ? '' : 'flex-col'}`}>
      <Player
        ref={player}
        controls
        preload="metadata"
        src={fileUrl(id)}
        aria-label={file.display_name}
        onLoadedMetadata={() => setSized(true)}
        onTimeUpdate={(e) => setNow(e.currentTarget.currentTime)}
        onSeeked={(e) => setNow(e.currentTarget.currentTime)}
        onError={() => setUnplayable(true)}
        className={side
          ? 'flex-1 min-w-0 min-h-0 h-full bg-black'
          : `shrink-0 block w-[calc(100%-1.5rem)] mx-3 my-3 ${Player === 'video' ? 'max-h-[60%] bg-black' : ''}`}
      />
      {side && captions && <Splitter label="Resize captions" after onWidth={setCaptionWidth} />}
      <div
        style={side ? { width: captionWidth } : undefined}
        className={side
          ? `max-w-[45%] shrink-0 min-h-0 flex-col border-l border-[var(--bevel-dark)] ${captions ? 'flex' : 'hidden'}`
          : 'flex-1 min-h-0 flex flex-col'}
      >
        {unplayable && <Message error>This browser cannot play this file. Its contents can still be searched.</Message>}
        {error && <Message error>{error}</Message>}
        {!error && !lines?.length && <Message>{note(file, lines)}</Message>}
        {lines?.length > 0 && (
          <ol ref={list} aria-label="Transcript" className="flex-1 min-h-0 m-0 px-2 pb-4 list-none overflow-y-auto">
            {lines.map((line, i) => (
              <li key={i} className={`border-l-3 ${i >= from && i < to ? 'border-[var(--good)]' : 'border-transparent'}`}>
                <button
                  type="button"
                  title="Play from here"
                  aria-current={i === current ? 'true' : undefined}
                  onClick={() => play(line)}
                  className={`w-full px-2 py-1 flex gap-3 text-left text-[13px] leading-relaxed cursor-pointer hover:underline ${i === current ? 'bg-[var(--mark)]' : ''}`}
                >
                  <span className="w-12 shrink-0 text-right text-[var(--text-2)] tabular-nums">{clock(line.start_seconds)}</span>
                  <span className="min-w-0 break-words">{line.text}</span>
                </button>
              </li>
            ))}
          </ol>
        )}
      </div>
    </div>
  );
}
