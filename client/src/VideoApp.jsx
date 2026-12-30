import { useEffect, useState } from 'react';
import { api, formatSize } from './api';
import Icon from './Icon';
import RecordingPreview from './RecordingPreview';
import { useSaved } from './saved';
import Splitter from './Splitter';
import { IconButton, Message } from './ui';

const isBoolean = (value) => typeof value === 'boolean';

// Opens and closes a side panel
const Toggle = ({ open, onClick, children }) => (
  <button type="button" aria-pressed={open} onClick={onClick} className={`btn h-7 px-2 text-sm cursor-pointer ${open ? 'pressed' : ''}`}>
    {children}
  </button>
);

// All videos in FolderMind, wherever they are, with a player. `files` tells when to look again.
export default function VideoApp({ files, selected, onSelect }) {
  const [videos, setVideos] = useState(null);
  const [error, setError] = useState('');
  const [showList, setShowList] = useSaved('video.list', true, isBoolean);
  const [captions, setCaptions] = useSaved('video.captions', true, isBoolean);
  const [listWidth, setListWidth] = useSaved('video.listWidth', 256, Number.isFinite);
  const { listings, binned } = files;

  useEffect(() => {
    const controller = new AbortController();
    api('/files/videos', { signal: controller.signal })
      .then((found) => {
        setVideos(found);
        setError('');
      })
      .catch((err) => {
        if (!controller.signal.aborted) setError(err.message);
      });
    return () => controller.abort();
  }, [listings, binned]); // after an upload, a move, a delete or a refresh

  const playing = videos?.find((v) => v.id === selected);

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      <div className="shrink-0 p-1 flex items-center gap-1">
        <Toggle open={showList} onClick={() => setShowList(!showList)}>Video list</Toggle>
        <Toggle open={captions} onClick={() => setCaptions(!captions)}>Captions</Toggle>
        <span className="mr-auto" />
        <IconButton icon="refresh" label="Refresh" onClick={files.reload} />
      </div>
      <div className="flex-1 min-h-0 mx-1 flex">
        <ul aria-label="Videos" style={{ width: listWidth }} className={`sunken max-w-[40%] shrink-0 m-0 p-1 list-none overflow-y-auto ${showList ? '' : 'hidden'}`}>
          {error && <Message error>{error}</Message>}
          {!error && !videos && <Message>Loading…</Message>}
          {videos?.length === 0 && <Message>No videos yet. Upload one in File Explorer.</Message>}
          {videos?.map((video) => (
            <li key={video.id}>
              <button
                type="button"
                title={`${video.folder_path}/${video.display_name}`.replace('//', '/')}
                aria-current={video.id === selected ? 'true' : undefined}
                onClick={() => onSelect(video.id)}
                className={`w-full px-2 py-1 flex items-center gap-2 text-left cursor-pointer ${video.id === selected ? 'bg-[var(--selected)]' : 'hover:bg-[var(--hover)]'}`}
              >
                <Icon name="video" size={20} />
                <span className="min-w-0">
                  <span className="block truncate text-[13px]">{video.display_name}</span>
                  <span className="block truncate text-[11px] text-[var(--text-2)]">
                    {video.folder_path} · {formatSize(video.size_bytes)}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ul>
        {showList && <Splitter label="Resize video list" onWidth={setListWidth} />}
        <div className="sunken flex-1 min-w-0 overflow-hidden">
          {playing ? <RecordingPreview key={playing.id} file={playing} Player="video" side captions={captions} /> : <Message>Choose a video to play it.</Message>}
        </div>
      </div>
      <p aria-live="polite" className="status m-1 px-2 py-0.5 text-[11px] truncate text-[var(--text-2)]">
        {videos ? `${videos.length} ${videos.length === 1 ? 'video' : 'videos'}` : ''}
      </p>
    </div>
  );
}
