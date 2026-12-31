import { createPortal } from 'react-dom';
import { fileUrl, folderZipUrl, inProject, isImage, isLocked, isMovable, isProject, isProjects, isShared, isVideo, mayChange, mayShare, nameOf, takes } from './api';
import { MenuButton } from './ui';

// What a right-click offers. `on` holds the actions that depend on the window:
// newFolder, uploadFiles, uploadFolder, paste, remove and, if it has one, open. `path` is
// the folder it shows. In a project, files can be cut, copied and deleted, but folders cannot.
// In a new tab, so that an error does not replace the app. A download closes the tab itself.
const download = ({ type, item }) =>
  window.open(type === 'folder' ? folderZipUrl(item.id) : fileUrl(item.id), '_blank', 'noopener');

export default function ItemMenu({ menu, files, on, path = [] }) {
  if (!menu) return null;
  const { clipboard, setClipboard } = files;
  const fromProject = !!menu.item?.project_id;
  const place = menu.type === 'folder' ? [...menu.path, menu.item] : path;
  const whole = menu.item ? [...(menu.path ?? path), menu.item] : path; // where it was asked
  const add = (at) => mayChange(at) && <MenuButton icon="project" onClick={() => files.addProject(at)}>Add a project</MenuButton>;
  const paste = clipboard && takes(place, clipboard) && (
    <MenuButton icon="paste" onClick={on.paste}>Paste "{nameOf(clipboard.item)}"</MenuButton>
  );

  // on the page itself, so that a small window does not cut it off
  return createPortal(
    <div className="window menu fixed z-50 w-52 text-xs" style={{ top: menu.y, left: menu.x }}>
      {menu.type === 'empty' ? (
        <>
          {!isLocked(path) && (
            <>
              <MenuButton icon="folderNew" onClick={on.newFolder}>New folder</MenuButton>
              <MenuButton icon="upload" onClick={on.uploadFiles}>Upload files</MenuButton>
              <MenuButton icon="folderUp" onClick={on.uploadFolder}>Upload folder</MenuButton>
            </>
          )}
          {!inProject(path) && add(path)}
          {paste}
        </>
      ) : (
        <>
          {on.open && <MenuButton icon="folderOpen" onClick={() => on.open(menu)}>Open</MenuButton>}
          {menu.type === 'folder' ? (
            <>
              <MenuButton icon="link" onClick={() => files.copyPath(menu)}>Copy path</MenuButton>
              {paste}
            </>
          ) : (
            <MenuButton icon="copy" onClick={() => setClipboard({ ...menu, action: 'copy' })}>Copy</MenuButton>
          )}
          {menu.type === 'file' && isVideo(menu.item.display_name) && (
            <MenuButton icon="player" onClick={() => files.playVideo(menu.item)}>Open with Video Player</MenuButton>
          )}
          {menu.type === 'file' && isImage(menu.item.display_name) && (
            files.wallpaper === menu.item.id
              ? <MenuButton icon="image" onClick={() => files.setWallpaper('')}>Remove wallpaper</MenuButton>
              : <MenuButton icon="image" onClick={() => files.setWallpaper(menu.item.id)}>Set as wallpaper</MenuButton>
          )}
          {menu.type === 'file' && /\.xlsx$/i.test(menu.item.display_name) && (
            <MenuButton icon="tests" onClick={() => files.runTests(menu.item)}>Open with Test Runner</MenuButton>
          )}
          <MenuButton icon="download" onClick={() => download(menu)}>
            {menu.type === 'folder' ? 'Download as zip' : 'Download'}
          </MenuButton>
          {isProject(menu.item) && (
            <>
              <MenuButton icon="refresh" onClick={() => files.refreshProject(menu.item)}>Check for changes</MenuButton>
              {mayShare() && !isShared(whole[0]) && (
                <MenuButton icon="upload" onClick={() => files.shareProject(menu.item)}>Move to Shared Space</MenuButton>
              )}
              <MenuButton icon="rename" onClick={() => files.rename(menu)}>Rename</MenuButton>
              {mayChange(whole) && <MenuButton icon="empty" danger onClick={() => files.removeProject(menu.item)}>Remove project</MenuButton>}
            </>
          )}
          {isProjects(menu.item) && add(whole)}
          {isMovable(menu) && (
            <>
              <MenuButton icon="cut" onClick={() => setClipboard({ ...menu, action: 'cut' })}>Cut</MenuButton>
              {!fromProject && <MenuButton icon="rename" onClick={() => files.rename(menu)}>Rename</MenuButton>}
              <MenuButton icon="bin" danger onClick={() => on.remove(menu)}>Move to Bin</MenuButton>
            </>
          )}
        </>
      )}
    </div>,
    document.body,
  );
}
