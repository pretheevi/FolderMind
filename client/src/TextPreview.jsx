import { useEffect, useMemo, useRef } from 'react';
import { findPassage, findRequest } from './passage';
import { Message } from './ui';
import { useFileText } from './useFileText';

const asIs = (text) => text;
const Plain = ({ text, start, end }) => text.slice(start, end);

// A file as text, after `format` has laid it out. The passage of a search result
// is marked. `Text` draws a part of it, such as in colour.
export default function TextPreview({ file, target, format = asIs, Text = Plain }) {
  const { text, error } = useFileText(file);
  const mark = useRef(null);
  const shown = useMemo(() => text && format(text), [text, format]);
  const found = useMemo(() => {
    if (!shown || !target?.text) return null;
    return target.heading?.startsWith('Postman: ')
      ? findRequest(shown, target.heading)
      : findPassage(shown, target.text);
  }, [shown, target]);

  useEffect(() => {
    mark.current?.scrollIntoView({ block: 'start' });
  }, [found]);

  if (error) return <Message error>{error}</Message>;
  if (text === null) return <Message>Loading…</Message>;
  if (text.includes('\0')) return <Message>This file is not text, so it has no preview.</Message>;
  const [start, end] = found ?? [shown.length, shown.length];

  return (
    <div tabIndex={0} className="h-full overflow-auto">
      <pre className="m-0 px-6 py-4 text-xs leading-relaxed whitespace-pre-wrap break-words">
        <Text text={shown} start={0} end={start} />
        {found && (
          <mark ref={mark} className="scroll-mt-4 bg-[var(--selected)] text-inherit">
            <Text text={shown} start={start} end={end} />
          </mark>
        )}
        <Text text={shown} start={end} end={shown.length} />
      </pre>
    </div>
  );
}
