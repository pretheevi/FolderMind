import { createPortal } from 'react-dom';
import { isProject, nameOf } from './api';
import { MenuButton } from './ui';

// What a right-click offers. `on` holds the actions that depend on the window:
// newFolder, uploadFiles, uploadFolder, paste, remove and, if it has one, open. Files
// of a project are changed in their own folder, so they have fewer choices.
export default function ItemMenu({ menu, files, on }) {
  if (!menu) return null;
  const { clipboard, setClipboard } = files;
  const fromProject = !!menu.item?.project_id;
  const paste = clipboard && !fromProject && (
    <MenuButton icon="paste" onClick={on.paste}>Paste "{nameOf(clipboard.item)}"</MenuButton>
  );

  // on the page itself, so that a small window does not cut it off
  return createPortal(
    <div className="window menu fixed z-50 w-48 text-xs" style={{ top: menu.y, left: menu.x }}>
      {menu.type === 'empty' ? (
        <>
          <MenuButton icon="folderNew" onClick={on.newFolder}>New folder</MenuButton>
          <MenuButton icon="upload" onClick={on.uploadFiles}>Upload files</MenuButton>
          <MenuButton icon="folderUp" onClick={on.uploadFolder}>Upload folder</MenuButton>
          <MenuButton icon="project" onClick={files.openProject}>Open project folder</MenuButton>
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
          {isProject(menu.item) && (
            <>
              <MenuButton icon="refresh" onClick={() => files.refreshProject(menu.item)}>Check for changes</MenuButton>
              <MenuButton icon="rename" onClick={() => files.rename(menu)}>Rename</MenuButton>
              <MenuButton icon="empty" danger onClick={() => files.removeProject(menu.item)}>Remove project</MenuButton>
            </>
          )}
          {!fromProject && (
            <>
              <MenuButton icon="cut" onClick={() => setClipboard({ ...menu, action: 'cut' })}>Cut</MenuButton>
              <MenuButton icon="rename" onClick={() => files.rename(menu)}>Rename</MenuButton>
              <MenuButton icon="bin" danger onClick={() => on.remove(menu)}>Move to Bin</MenuButton>
            </>
          )}
        </>
      )}
    </div>,
    document.body,
  );
}
