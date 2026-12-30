// Which icon each kind of file gets
const KINDS = [
  { ext: ['pdf'], icon: 'pdf' },
  { ext: ['xlsx', 'csv'], icon: 'sheet' },
  { ext: ['docx', 'txt'], icon: 'text' },
  { ext: ['md'], icon: 'markdown' },
  { ext: ['html'], icon: 'web' },
  { ext: ['json', 'xml'], icon: 'code' },
  { ext: ['mp3', 'm4a', 'wav', 'ogg', 'opus', 'flac', 'aac'], icon: 'audio' },
  { ext: ['mp4', 'm4v', 'mov', 'webm', 'mkv'], icon: 'video' },
  { ext: ['png', 'jpg', 'jpeg', 'gif', 'webp', 'ico', 'svg'], icon: 'image' },
  {
    ext: ['js', 'jsx', 'ts', 'tsx', 'mjs', 'cjs', 'py', 'java', 'kt', 'cs', 'go', 'rs', 'rb', 'php', 'c', 'h', 'cpp', 'hpp',
      'swift', 'sh', 'ps1', 'bat', 'sql', 'css', 'scss', 'less', 'vue', 'svelte', 'yml', 'yaml', 'toml', 'ini'],
    icon: 'code',
  },
];

export const extOf = (name) => name.split('.').pop().toLowerCase();
export const kindOf = (name) => KINDS.find((k) => k.ext.includes(extOf(name)))?.icon ?? 'other';
