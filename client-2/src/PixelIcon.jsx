// Small icons drawn to match the ones in ./icons: "#" outline, "o" blue, "w" light, "y" yellow
const DRAWN = {
  search: [
    '...#####......', '..#wwwww#.....', '.#wwoooww#....', '.#woowwww#....', '.#wowwwww#....', '.#wwwwwww#....',
    '..#wwwww##....', '...######y#...', '........#yy#..', '.........#yy#.', '..........#y#.', '...........#..',
  ],
  sun: [
    '......##......', '..#...##...#..', '...#......#...', '.....####.....', '....#yyyy#....', '.##.#yyyy#.##.',
    '.##.#yyyy#.##.', '....#yyyy#....', '.....####.....', '...#......#...', '..#...##...#..', '......##......',
  ],
  moon: [
    '.....####.....', '...##yy#......', '..#yyy#.......', '..#yyy#.......', '.#yyy#........', '.#yyy#........',
    '.#yyyy#.....#.', '.#yyyyy#####..', '..#yyyyyyyy#..', '..#yyyyyyy#...', '...##yyy##....', '.....###......',
  ],
  upload: [
    '......##......', '.....#oo#.....', '....#oooo#....', '...#oooooo#...', '..####oo####..', '.....#oo#.....', '.....#oo#.....',
    '.....####.....', '..............', '.############.', '.#wwwwwwwwww#.', '.############.',
  ],
  folderUp: [
    '..............', '.####.........', '#wwww#######..', '#wwwwwoowwww#.', '#wwwwoooowww#.', '#wwwooooooww#.', '#wwwwwoowwww#.',
    '#wwwwwoowwww#.', '#wwwwwoowwww#.', '#wwwwwwwwwww#.', '.###########..', '..............',
  ],
  refresh: [
    '..............', '....#####..#..', '...#ooooo##o#.', '..#oo###oooo#.', '.#oo#..#oooo#.', '.#o#....#####.', '.#####....#o#.',
    '.#oooo#..#oo#.', '.#oooo###oo#..', '.#o##ooooo#...', '..#..#####....', '..............',
  ],
  restore: [
    '..............', '....#.........', '...##.........', '..#o#####.....', '.#ooooooo##...', '..#o####ooo#..', '...##...#oo#..',
    '....#....#oo#.', '.........#oo#.', '........#oo#..', '.....###oo#...', '.....#####....',
  ],
  empty: [
    '.....####.....', '..##########..', '.#wwwwwwwwww#.', '..##########..', '..#wwwwwwww#..', '..#wowwwwow#..', '..#wwowwoww#..',
    '..#wwwoowww#..', '..#wwowwoww#..', '..#wowwwwow#..', '..#wwwwwwww#..', '..##########..',
  ],
  link: [
    '..............', '..............', '..#####.......', '.#ooooo#......', '#oo###oo#.....', '#o#.####o####.', '#oo##o##oo##o#',
    '.#ooooo#..#oo#', '..####o###oo#.', '.....#ooooo#..', '......#####...', '..............',
  ],
};
const FILL = { '#': 'var(--text)', o: 'var(--drawn)', w: 'var(--surface)', y: '#f0c96a' };

// `icon` is the address of a picture, or the name of one drawn above
export default function PixelIcon({ icon, size = 18 }) {
  const rows = DRAWN[icon];
  if (!rows) return <img src={icon} alt="" width={size} height={size} draggable={false} className="shrink-0 object-contain" />;
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 14 12" shapeRendering="crispEdges" className="shrink-0">
      {rows.flatMap((row, y) =>
        [...row].map((c, x) => FILL[c] && <rect key={`${x},${y}`} x={x} y={y} width="1" height="1" fill={FILL[c]} />),
      )}
    </svg>
  );
}
