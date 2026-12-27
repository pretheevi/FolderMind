// The two hidden inputs behind "Upload files" and "Upload folder"
export default function UploadInputs({ fileInput, folderInput, onPick }) {
  const pick = (e) => {
    const picked = Array.from(e.target.files);
    e.target.value = '';
    onPick(picked);
  };
  return (
    <>
      <input ref={fileInput} type="file" multiple hidden onChange={pick} />
      <input ref={folderInput} type="file" webkitdirectory="" hidden onChange={pick} />
    </>
  );
}
