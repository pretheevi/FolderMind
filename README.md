# FolderMind

A document manager that AI assistants can search. Upload and organize files on a
small desktop in the browser, and let Claude or another assistant answer
questions from them.

The server has **no chat model**. It does the retrieval; the assistant writes the
answer from the text it gets back.

![FolderMind in light mode. A question about flat bread finds the right section of a recipe and opens it](docs/screenshots/search-light.png)

*Ask a question, then click a passage to open the file at that heading.*

![FolderMind in dark mode. A question about a late order opens an Excel file at the matching row](docs/screenshots/excel-dark.png)

*The same for Excel, in dark mode: the file opens at the sheet and row.*

![A JSON file on indented lines, with names, text, numbers and brackets in different colours](docs/screenshots/json-dark.png)

*Every file type has a preview.*

![Two windows on a dark desktop. The File Explorer lies over the FolderMind RAG window](docs/screenshots/windows-dark.png)

*The app is a small desktop, with windows you can move and resize.*

![The same search in the retro style, with pixel icons, navy title bars and pink buttons](docs/screenshots/retro-light.png)

*The retro style. Both styles have light and dark colours. The bakery files are made up.*

## How it works

```
React app ──upload──> FastAPI ──> split into chunks ──> Ollama embeddings
                         │                                   │
                         └──> original file in storage/      ▼
                                                  PostgreSQL + pgvector
                                                             ▲
Claude / AI assistant ──HTTP or MCP──> search, count, rows ──┘
```

1. A file is uploaded (up to 20 MB, 100 MB for a recording or 500 MB for a video) and validated.
2. It is read into its natural sections (headings, pages, rows, requests).
3. Sections are split into chunks and embedded with `nomic-embed-text`
   (768 numbers per chunk), in the background.
4. An assistant asks a question and answers from the returned text.

Supported types: `.txt` `.md` `.html` `.pdf` `.csv` `.json` `.xml` `.docx`
`.xlsx`, including Postman collections, pictures: `.png` `.jpg` `.jpeg` `.webp` `.gif`,
recordings: `.mp3` `.m4a` `.wav` `.ogg` `.opus` `.flac` `.aac`,
and videos: `.mp4` `.m4v` `.mov` `.webm` `.mkv`.
In a project folder, code and any other
text file too.

### Project folders

A project is a folder, such as a cloned repository, that FolderMind shows and searches as it
is on disk. All projects are in **Projects**, a fixed folder in the app that, like the Bin,
cannot be renamed, moved or deleted. On disk they are in `projects/`, next to `server/`.
When a file in a project changes, by an editor, Git or an AI assistant, the app and search
follow in a few seconds.

- **Upload a folder** with **Add a project**. From Shared Space it goes into the shared
  Projects folder, which needs an editor or admin; from anywhere else into **Projects** in
  your own My Space, which only you see. `.git`, `node_modules`, environments, build
  folders and secret files are not kept. One project takes up to 1 GB, 100 MB a file.
- **Share a project of your own** with **Move to Shared Space** in its menu, as an editor
  or admin. Nothing is read again.
- **The copy is on the server**, in `projects/`. Changing your own folder afterwards
  changes nothing; upload it again.
- **Only changed text is embedded.** A file is read again when its size or time
  changed, and indexed again when its contents changed. Code is split at its functions
  and classes, and a chunk whose text is the same keeps its embedding. Changing one
  function of six embedded 1 of 7 chunks. Moving a file embeds nothing; renaming it
  embeds that file again, because the name is part of each chunk, but a recording or video
  is not listened to or watched again.
- **Pictures, recordings, videos, scanned pages and pictures in documents are searched too,**
  as described below. They are read one at a time in the background, quick ones first, and
  code never waits for them: with a video being read, a new function was found after 4 seconds.
  This goes on after a restart; a file that was half read starts again.
- **A file being read stays free.** A temporary copy is read, so you or Git can change, move
  or delete the original meanwhile.
- **Files change only when you ask.** In the app you can cut, copy, paste, drag and delete single
  files of a project, and that happens to the real files. A deleted one waits in the Bin and
  can be restored to its place. Nothing is ever replaced: a second file with the same name is
  refused or gets another name. Files cannot be edited or renamed here, and folders of a
  project cannot be changed. Removing an uploaded project deletes its files from the server.
- **Left out:** `.git`, `node_modules`, Python environments, everything in `.gitignore`,
  and files that usually hold secrets, such as `.env`, `*.pem` and `*.key`. A password
  written in ordinary code is not left out.
- **Shown but not searched:** lock files, minified files, SVG images, logs, text files
  over 500 KB, pictures under 100 pixels high or wide, and files over the upload limits.
- A project can have up to 5,000 files.

### Pictures

A picture can be found in two ways. Both run on your computer, and no AI writes a description.

| | Made by | Finds |
|---|---|---|
| How it looks | `nomic-embed-vision-v1.5`, one embedding a picture | "sailing boat at sunset" |
| The words in it | RapidOCR, saved as ordinary text | "receipt 4417" |

- A picture is ready about a second after its turn comes. It can be found by its look
  first, and by its words a moment later.
- Search returns pictures as a separate list, because their scores are on another scale than
  those of text. A picture is only listed if it is close enough to the question, at most four.
- On ten drawn test pictures and 20 questions, the look alone put the right picture first
  19 times, and look or words did so every time. Real photos will be harder.
- Table columns can lose their order, and handwriting may be read wrongly.

**In a PDF,** pictures and scanned pages work the same way and stay connected to the PDF and
their page. A search result opens the PDF at that page.

- A page with almost no text of its own is drawn and read as a scan, about 2 seconds a page.
  A scan that already has a text layer is not read again.
- Other pictures are cut out of the page as a reader sees them. Those under half an inch are
  skipped, a logo on every page is saved once, and one PDF can have up to 300 pictures.
- The text of the PDF can be searched first, while the pictures are still being read. If the
  server restarts in between, the pictures are missing until the PDF is uploaded again.

**In a Word or Excel file,** a picture is connected to the nearest heading above it, or to
the sheet and row under its top left corner. A search result opens the file there.

- Its words are indexed together with that heading, or with the row's number and test case ID.
- Each picture is saved once, where it is used first. Parts cropped away in Office are not kept.
- Left out: pictures under 32 pixels, those in Word headers and footers, linked pictures
  (nothing is downloaded), drawings in the EMF or WMF format, Excel charts, and pictures
  placed *in* an Excel cell instead of over the cells.
- As with a PDF, the text can be searched first, and one file can have up to 300 pictures.

### Recordings

Speech in a recording is turned into text on your computer by `faster-whisper` with the
`small` Whisper model. Every sentence keeps its time, so a search result opens the
recording there, next to a transcript. Clicking a sentence plays it.

- It runs in the background, one recording at a time. On a 4-core laptop an hour of speech
  takes about 17 minutes. It can be searched when all of it is done.
- On a made-up meeting of 73 seconds with computer voices, about 9 of 100 words differed, mostly
  because numbers and dates were written another way. With loud noise added it was 10 of 100,
  and names were heard wrongly. The faster `base` model got 21 wrong with that noise.
- Pauses and music are left out. A recording without speech can be played, not searched.
- Several languages are understood, but search works best in English. One recording is read
  in one language. It is not noted who is speaking.
- A recording can be up to 4 hours long.
- To use another model, set `SPEECH_MODEL` in `server/.env`, such as `Systran/faster-whisper-base`,
  and download it with the command in [Run](#run).

### Videos

A video is found in three ways, and a result opens it at that moment: by what is said, as in
a recording, by how it looks, and by the text on screen, as in a picture.

- One frame is taken every 5 seconds, or up to 600 spread over a long video. A frame that
  looks like the one before is skipped, so a slide counts once. Something shown for less than
  5 seconds can be missed.
- Text on screen is saved where it appears first, not again on every frame.
- Search shows the best frame of a video only, because its frames look much alike.
- Speech can be searched first, while the frames are still being read. A made-up 73-second talk
  with five slides took 26 seconds. A video that moves all the time takes about 2 seconds a
  frame, so an hour of it can take over half an hour, and it is read in the background.
- A small copy of each frame is kept in `storage/`, for the search results.
- A browser may not play every video, such as some `.mkv` and `.mov` files. It can still be searched.
- It needs both the picture models and the speech model; see [Run](#run).

### What is stored

| Where | What |
|---|---|
| `server/storage/` | The original file, unchanged, the pictures from inside documents and small copies of video frames |
| `folders`, `files` | Folder tree, file name, path, size, indexing status |
| `document_chunks` | Chunk text, embedding, and the Excel row or PDF page it came from |
| `transcript_lines` | One per sentence in a recording or video, with its start and end |
| `pictures` | One per picture, scanned page or video frame: its file, page, heading, row or time, size, words and the embedding of its look |
| `sheets` | One per Excel sheet: name, order, hidden, header rows, columns |
| `sheet_rows` | One per Excel data row, its values as JSON |
| `projects` | One per project folder: where it is, its state and its last update |
| `bin_items` | One per deleted file or folder: its old folder, old path and when it was deleted |

### Server code

| Where in `server/` | What |
|---|---|
| `main.py`, `mcp_server.py` | What you start: the API and the MCP server |
| `routes/` | API endpoints |
| `document/` | Reading, checking, cleaning and chunking files, and masking secrets |
| `project/` | Listing a project folder, finding what changed, watching it, reading its media, and moving its files |
| `search/` | Indexing, search, reranking, counting, row queries and the File Map |
| `db/` | Database connection, table changes, file and folder queries |
| `tests/` | Automated tests |
| `evaluation/` | Measures search quality, with made-up files and with a public question set |

## Chunking

Files are split along their structure first, and only then by size.

| File | One section is |
|---|---|
| Markdown, Word, HTML | A heading and its text |
| PDF | A page |
| Excel, CSV | A row |
| Postman collection | A request, plus a list of each folder's contents |
| JSON, XML | A top-level item or element |

- A section over **500 characters** is split by paragraph, then line, sentence
  and word, with up to 50 characters of overlap. Excel rows and Postman requests
  may be **1,500 characters**, to stay whole.
- Every chunk starts with `File: <name>`. Split pieces repeat their heading.
- A heading with no text of its own joins the section below it.
- Postman headers, auth, variables and form values are not indexed, because they
  can hold secrets.

### Cleaning Excel sheets

- Finds one-row or two-row headers and joins them into one name per column, such
  as `Release 1 - Status`.
- Fills values merged down, such as a module name, into every row they cover.
- Treats a merged banner row as a `Section` for the rows below it.
- Keeps title rows and sheets without headers, labelled by column letter.

The header rules are guesses. Check them with
`GET /api/files/{id}/sheet-report`.

## Search strategies

There are three ways to ask, for three kinds of question, and a way to read on
from what they find.

### 1. Search: "What does the document say about X?"

```
question ──> by meaning (pgvector) ──┐
        └──> by keyword (full text) ─┴─> merge ──> up to 25 candidates
                                                        │
             best 10 + neighbours <── rerank each against the question
```

1. **Candidates.** Search by meaning (cosine distance) and by keyword (PostgreSQL
   full text, where rare words count more) and merge the results. The same chunk,
   or the same text in a copied file, is compared once.
2. **Reranking.** A local cross-encoder reads the question and each candidate
   together and gives a score from 0 to 1. This is more accurate than comparing
   embeddings, but too slow to run on every chunk.
3. **Neighbours.** The chunk before and after each match is added as context.
   Matches stay in rank order.

A folder limits the search to it and its subfolders. A path such as
`/Work/Projects` in the question does the same when no folder is given.

If the reranker is off, missing or fails, search still works: it keeps the hybrid
order, and the response says so and why.

#### Searching in rounds

The server never decides to search again; the assistant does. Each response lists
the chunk ids it returned. Sending them back as `exclude_chunk_ids` gives
different text the next time, so rounds cannot repeat and always come to an end.

### 2. Count: "How many test cases mention X?"

Goes through everything, not just the closest matches, and returns the exact
number of rows containing **all** the keywords. A keyword matches the start of a
word. Excel rows come from the database and other files are read from disk.

### 3. Row query: "How many GET endpoints failed?"

Filters the saved Excel rows by column value, then counts or groups them.

### Reading on: "Show me all of that section"

Search returns pieces. To miss nothing, an assistant can take the `file_id` from a
result and read the whole document, or one heading, sheet, page or range of rows.

## API

Base URL: `http://127.0.0.1:8000/api`. Interactive docs are at `/docs` on the
same server.

Every endpoint needs a login, except those for logging in. The app uses a cookie. An
assistant or a script sends an API token, made in the app under **Account**:

```bash
curl -H "Authorization: Bearer $FOLDERMIND_TOKEN" http://127.0.0.1:8000/api/items
```

Keep the token in an environment variable, not in a file that is committed.

### Accounts

| Endpoint | What |
|---|---|
| `GET /auth/status` | Who is logged in, and whether the first account is still to be made |
| `POST /auth/setup` | The first account, an admin. Only while there are no users |
| `POST /auth/login`, `POST /auth/logout` | Start and end a session |
| `POST /auth/password` | Change your own password |
| `GET`, `POST /auth/tokens`, `DELETE /auth/tokens/{id}` | Your API tokens |
| `GET`, `POST /auth/users`, `PATCH /auth/users/{id}` | Admins: users, roles and temporary passwords |

The roles are `admin`, `editor` and `member`. An admin manages users and projects.

### Shared Space and My Space

| Folder | Who sees it | Who changes it |
|---|---|---|
| **Shared Space**, with the projects | Every user | Editors and admins |
| **My Space** | Its owner only, not even an admin | Its owner |

The same holds for search, counting, the File Map, the Bin and downloads. Members can
copy a shared file into their My Space, and every user can mark test results. Something
made or uploaded without a folder goes into My Space. Whoever controls the server or
the database can still read every file.

The MCP server reads the database itself. It sees only Shared Space, unless
`FOLDERMIND_TOKEN` holds an API token; then it sees what that user sees.

### Folders and files

| Method and path | Does |
|---|---|
| `GET /items?folder_id=` | Folders and files inside a folder (root if omitted) |
| `POST /folders/` | Create a folder |
| `PATCH /folders/{id}/rename`, `/move` | Rename or move a folder |
| `DELETE /folders/{id}` | Move a folder and everything in it to the Bin |
| `GET /files/videos` | Every video, with the path of its folder |
| `POST /files/upload` | Upload a file (`file`, optional `folder_id`) |
| `GET /folders/{id}/download` | Download a folder and everything in it as a zip file |
| `PATCH /files/{id}/rename`, `/move` | Rename or move a file |
| `POST /files/{id}/copy` | Copy a file with its chunks and rows |
| `DELETE /files/{id}` | Move a file to the Bin |
| `GET /bin` | What is in the Bin, with its old path, newest first |
| `POST /bin/{id}/restore` | Put an item back where it was |
| `DELETE /bin/{id}` | Delete one item for good |
| `DELETE /bin` | Empty the Bin: delete everything in it for good |

### Projects

| Method and path | Does |
|---|---|
| `GET /projects` | All projects, their state, how much the last update embedded and how many pictures, recordings and such are still to be read (`media_waiting`) |
| `POST /projects/uploads` | Start an upload: `{"name": "my-app", "shared": false}` |
| `PUT /projects/uploads/{id}/files?path=src/app.py` | Send one file, as the request body |
| `POST /projects/uploads/{id}/finish`, `DELETE /projects/uploads/{id}` | Make the project, or give up |
| `POST /projects/{id}/refresh` | Look for changes now |
| `DELETE /projects/{id}` | Remove it; an uploaded one with its files |

Projects are at `/Shared Space/Projects/<name>` or `/My Space/Projects/<name>`. Files in them can be moved, copied and deleted with the
endpoints for files, which change the real files. Renaming a file, uploading, and any change to
a folder inside a project give a 409. A search result from a project has the real path in
`disk_path`, so an assistant can edit that file.

### Test runs

| Method and path | Does |
|---|---|
| `GET /test-runs` | Excel sheets that have rows |
| `GET /test-runs/{file_id}/sheets/{position}` | The cases and their results |
| `PUT /test-runs/{file_id}/sheets/{position}/rows/{row}` | Save a result: `status`, `note` |
| `GET /test-runs/{file_id}/sheets/{position}/export` | A copy of that sheet with the results |

| `GET /file-map` | Every indexed file as a point, with its closest files |

### Preview

| Method and path | Does |
|---|---|
| `GET /files/{id}/content` | The original file |
| `GET /files/{id}/transcript` | What is said in a recording or video, sentence by sentence with times |
| `GET /files/{id}/pictures/{picture_id}` | One picture of a search result |
| `GET /files/{id}/sheets` | Saved sheets of an Excel file |
| `GET /files/{id}/sheets/{position}/rows?offset=&limit=` | Cleaned rows, a page at a time |
| `GET /files/{id}/sheet-report` | Detected headers, columns and warnings |

### Reading

| Method and path | Does |
|---|---|
| `GET /files/{id}/outline` | What a document contains: sheets, headings, pages or requests, with sizes |
| `GET /files/{id}/text` | The whole document as text, or one part of it |

Options for `/text`:

| Option | Meaning | Default |
|---|---|---|
| `heading` | This heading and the smaller ones below it | everything |
| `sheet` | Excel sheet; needed if there are several | none |
| `start`, `end` | Rows in Excel and CSV, pages in PDF, sections in other files | everything |
| `max_chars` | Most text in one reply, up to 100,000 | 20,000 |
| `offset` | Where to continue: the `next_offset` of the last reply | 0 |

```
GET /files/{id}/text?sheet=FrontDesk&start=137&end=139
GET /files/{id}/text?heading=Login
```

If `next_offset` is not null, there is more to read. Labelled secrets are masked.
A large Excel file takes 1 to 3 seconds, because the workbook is read each time.

### Questions

#### `POST /search`

| Field | Meaning | Default |
|---|---|---|
| `question` | What to look for; matches are scored against it | required |
| `folder_path` or `folder_id` | Search only this folder and its subfolders | everything |
| `limit` | Best matches to return | 10 |
| `candidate_limit` | Chunks to compare first, at most 100 | 25 |
| `exclude_chunk_ids` | Chunks already seen in earlier rounds | none |
| `refinement` | Extra words to search for, without changing the scoring | none |
| `include_neighbours` | Also return the text around each match | `true` |
| `round` | Your own round number, returned unchanged | none |

```json
{ "question": "How does login work?", "folder_path": "/Work", "limit": 1 }
```

```json
{
  "chunks": [
    {
      "source": "guide.md",
      "text": "File: guide.md\n\n## Login\nUsers sign in with ...",
      "chunk_id": "3f0c9a52-6a51-4b0e-9d53-0f6a2f1f7c11",
      "file_id": "a1d2c3b4-0000-4000-8000-000000000001",
      "file_name": "guide.md",
      "folder_path": "/Work/Docs",
      "location": { "heading": "Login" },
      "picture_id": null,
      "is_match": true,
      "neighbour_of": null,
      "score": 0.94,
      "similarity": 0.71,
      "found_by": ["meaning", "keywords"],
      "duplicates": []
    }
  ],
  "pictures": [],
  "returned_chunk_ids": ["3f0c9a52-6a51-4b0e-9d53-0f6a2f1f7c11"],
  "candidate_count": 25,
  "result_count": 1,
  "more_candidates_available": true,
  "retrieval": {
    "round": null,
    "ranking": "reranker",
    "reranker_model": "Xenova/ms-marco-MiniLM-L-6-v2",
    "fallback_reason": null,
    "limit": 1,
    "candidate_limit": 25,
    "max_candidate_limit": 100,
    "excluded_count": 0,
    "folder_path": "/Work"
  }
}
```

- `pictures` lists pictures that look like the question, each with `picture_id`, `file_id`,
  `file_name`, `folder_path`, `location` (page, heading, time, or sheet and row), `width`, `height` and `similarity`. It is empty when none is close, and in
  later rounds (with `exclude_chunk_ids`). Words in a picture are in `chunks`.
- `picture_id` in a chunk is set when its text was read from a picture or a scanned page.
- `location` holds `page`, `time` and `seconds` (in a recording or video), `sheet` and `row`, or `heading`, and only what is
  known. It is empty for a plain text file.
- `score` is empty when the hybrid order was used. A neighbour has no score; it
  names its match in `neighbour_of`.
- `more_candidates_available` means other chunks exist in the folder, **not**
  that they are relevant.

The next round, with other words and without the text already seen:

```json
{
  "question": "How does login work?",
  "refinement": "sign in authentication session",
  "folder_path": "/Work",
  "exclude_chunk_ids": ["3f0c9a52-6a51-4b0e-9d53-0f6a2f1f7c11"],
  "round": 2
}
```

#### `POST /count` and `POST /rows`

`POST /count`: `keywords`, optional `folder_path`, `limit`, `full`, `fields`.

```json
{ "keywords": ["login", "timeout"], "fields": ["TC ID", "Title"] }
```

`POST /rows`: optional `file`, `sheet`, `where`, `keywords`, `group_by`,
`fields`, `limit`, `folder_path`.

```json
{ "sheet": "API Tests", "where": { "Method": "GET" }, "group_by": "Status" }
```

`where` matches a whole value, ignoring case. The response lists files under
`not_loaded` if their rows were never saved; they are not in the total.

## The app

The app looks like a desktop with seven apps. Double-click an icon to open one. Minimize
it to the taskbar and it comes back as you left it; closing it starts it afresh.
The first two open at full size. Drag a title bar to move a window, drag an edge or corner to
resize it, and double-click the title bar for full size and back.

- **FolderMind RAG:** the folder tree, open files and search, side by side.
- **File Explorer:** one folder at a time with big icons, an address bar and the Bin.
  Double-click a file to open it in FolderMind RAG.
- **Test Runner:** the rows of any Excel sheet, one at a time, also opened from the file's menu, on the sheet last seen in the preview. Mark each one
  Pass, Fail or NA with a note, and download a copy of that sheet with the results filled in.
  The uploaded file is not changed; the copy may lose drawings that Excel shapes hold.
- **Wallpaper:** an image file's menu has **Set as wallpaper**. Remove it there or under
  **Theme**.
- **Video Player:** every video in one list, wherever it is, with a player and the
  transcript on its right. The video list and the captions can each be closed or
  dragged wider. A video file's menu has **Open with Video Player**.
- **File Map:** every indexed file as an icon for its type, coloured by folder, near the
  files that mean something alike. It is drawn from the embeddings that search uses; the
  server saves it and makes it again in the background when files change. Its side panel
  searches like FolderMind RAG: click a result to see that file and the files closest to
  it, double-click to open it.
- **Account:** your password and API tokens, and for an admin the users. **Log out**
  is on the taskbar.
- **Bin:** deleted files, with buttons to restore them, delete them for good or empty
  the Bin. Its icon shows how many there are.

All show the same files, and a change in one shows in the others. The **Theme**
button in the taskbar changes the look: a modern or a retro style, each in light or dark
colours or the same as your computer. Your browser remembers the choice.

After a refresh, the desktop comes back as you left it: windows and their places, open files
and open folders. The browser saves only ids and sizes for this, not file names, contents or
searches, so you ask a question again after a refresh. Closing an app forgets its state.

- **Files and folders:** upload (files or folders), download (a folder as a zip), new
  folder, rename, cut, copy, paste, delete and copy path, in both apps. The folder tree also has a name filter.
- **Projects:** "Add a project" uploads a folder, see [Project folders](#project-folders).
- **Dragging:** drag a file or folder onto a folder to move it, or onto the Bin. Hold it
  over a taskbar button to bring that window up. Drop files or folders from your
  computer onto a folder to upload them.
- **Search:** lists the passages that best answer a question, each marked as closely
  related, a possible match or "not sure". Click one to open the file at that heading
  (Markdown, Word, HTML), page (PDF), row (Excel, CSV) or passage (text, JSON, XML).
  It shows passages from your files, not a written answer.
- **Bin:** deleted files and folders wait here, and search and the
  assistant no longer find them. Restore one to its old folder, which is made again
  if it is gone, or delete it for good. The Bin itself cannot be deleted.
- **Tabs:** one click opens a temporary tab; a double-click keeps it.
- **Excel preview, Original:** the uploaded sheet with merged cells, colours and
  column widths. Click a cell to read all of it.
- **Excel preview, Cleaned:** the rows that search and the assistant use.
- **Markdown preview:** the formatted page, with tables, or its source text. HTML in
  a file is shown as text, never run, and images are not loaded.
- **PDF and Word preview:** a PDF opens in the browser's own viewer.
  A Word file is drawn in a locked frame that runs no scripts and loads nothing from
  other servers; the layout is close to Word's, not exact.
- **Code and pictures:** any other text file is shown as plain text, and pictures as they are.
- **CSV, JSON, XML, HTML and text preview:** CSV as a table, JSON (in colour) and XML
  on indented lines, HTML as a page in the same locked frame as Word. All but
  text can also be shown as their source.
- **Links in XML:** a web address opens in a new browser tab. The name of another file, such
  as `images/moon.png` or `../other.xml`, opens that file if it is in FolderMind at that place.
  Nothing is fetched from the web, so search does not know what is behind a web address.

## Claude integration

An assistant can connect in two ways.

**HTTP.** A coding assistant such as Claude Code calls the endpoints above with
`curl` or the Postman CLI, and sends an API token.

**MCP.** `server/mcp_server.py` offers these tools:

| Tool | Use |
|---|---|
| `search_documents` | Best matching text with its source, score and chunk ids |
| `count_test_cases` | Exact count and list of spreadsheet rows |
| `query_sheet_rows` | Filter, count and group Excel rows by column |
| `document_outline` | What one document contains, to choose a part to read |
| `read_document` | The full text of a document, or one part of it |
| `excel_sheet_report` | Sheets, headers and columns of an Excel file |
| `list_projects` | The project folders, where they are on disk and whether search is up to date |

`search_documents` takes the same options as `/search`, except `folder_id` and
`round`. Its description tells the assistant that:

- results are evidence, not everything the documents say;
- it must not claim to have read every document;
- exact counts come from `count_test_cases` or `query_sheet_rows`;
- it may search again with `exclude_chunk_ids` and `refinement`, and should stop
  when new rounds add nothing.

For example, "How is a locked account reopened?" might become:

1. `search_documents(question="How is a locked account reopened?")`: finds the
   lockout rule, but not how to undo it.
2. `search_documents(question="How is a locked account reopened?",
   refinement="unlock reset admin", exclude_chunk_ids=[ids from round 1])`:
   finds the admin steps.
3. The assistant answers, naming both files.

`server/mcp-extension/` holds a manifest for installing it in a desktop client.
The paths in `manifest.json` are specific to one machine; change them to yours.

## Run

These steps run it on your own computer. For a server that others reach, see
[DEPLOY.md](DEPLOY.md). A Windows app for either is in [desktop/](desktop/README.md).

You need:

- [Python](https://www.python.org/) 3.13 and [Node.js](https://nodejs.org/) 24
- [PostgreSQL](https://www.postgresql.org/) with the
  [pgvector](https://github.com/pgvector/pgvector#installation) extension
- [Ollama](https://ollama.com/)

The commands are for PowerShell and start in the project folder.

**1. Get the embedding model and make an empty database**

```powershell
ollama pull nomic-embed-text
```

```powershell
createdb -U postgres foldermind
```

If `createdb` is not found, use its full path, such as
`C:\Program Files\PostgreSQL\19\bin\createdb.exe`, or make the database in pgAdmin.

**2. Install the server**

```powershell
cd server; python -m venv venv; .\venv\Scripts\pip install -r requirements.txt; copy .env.example .env
```

Open `server/.env` and set `DATABASE_URL` to your own user and password. Then
download the reranking model once (about 23 MB). The server never downloads it
itself, and search still works without it, but ranks less well
(restart the server if it was already running):

```powershell
cd server; .\venv\Scripts\python.exe -m search.reranker
```

To upload pictures, also download the two picture models once (about 130 MB):

```powershell
cd server; .\venv\Scripts\python.exe -m search.pictures
```

To upload recordings or videos, download the speech model once (about 490 MB):

```powershell
cd server; .\venv\Scripts\python.exe -m search.speech
```

**3. Start the server**

It creates its tables the first time, and listens on <http://127.0.0.1:8000>.

```powershell
cd server; .\venv\Scripts\fastapi.exe dev main.py
```

**4. Start the app** in a second terminal, then open <http://localhost:5174>

```powershell
cd client; npm install; npm run dev
```

**5. Make the first account** on the screen that appears. It is the admin, so do this
before anyone else can reach the app.

The app's icons and colours are described in [client/README.md](client/README.md).

### Reranker settings

Optional, in `server/.env`:

| Setting | Meaning | Default |
|---|---|---|
| `RERANKER_ENABLED` | `false` keeps the hybrid order | `true` |
| `RERANKER_MODEL` | Hugging Face repository with an ONNX cross-encoder | `Xenova/ms-marco-MiniLM-L-6-v2` |
| `RERANKER_FILE` | Model file in that repository | `onnx/model_int8.onnx` |
| `RERANKER_MAX_TOKENS` | Longer question and chunk pairs are cut to this | `512` |
| `RERANKER_THREADS` | Processor threads to use | half of them |

After changing the model, run `python -m search.reranker` again and restart the server.

### Performance

Measured on a 4-core laptop (i5-1145G7, no GPU) with 25 candidates:

| Model | Download | Scoring time | Languages |
|---|---|---|---|
| `Xenova/ms-marco-MiniLM-L-6-v2` (default) | 23 MB | about 1.2 s | English |
| `onnx-community/bge-reranker-v2-m3-ONNX` | 570 MB | 18 to 24 s | Many |

The larger model also needs about 1.2 GB of memory.

Where the expected spreadsheet row landed, for 15 reworded questions:

| Ranking | 1st | Top 3 | Top 10 | Whole search |
|---|---|---|---|---|
| Hybrid only | 4 | 8 | 12 | 0.5 s |
| Default model | 7 | 9 | 14 | 2 s |
| Larger model | 11 | 13 | 14 | 18 s |

The larger model puts the right row first more often. With 10 results returned, an
assistant sees the row equally often with either. This is a small test on one set
of files, so treat it as a guide.

- The model loads once, in the background when the server starts. The MCP server
  is a separate process and loads its own copy on the first search.
- Search by meaning compares every chunk, which takes about 0.15 s for 7,000 chunks
  and grows with the collection. The vector index is not used, because it missed
  close matches: with it, search never saw the closest chunk for 6 of 15 test
  questions.
- Time grows with `candidate_limit`. Lower it for speed, raise it to find more.
- Indexing does not use the reranker.

### Tests

```powershell
cd server; .\venv\Scripts\python.exe -m unittest
```

The tests use fake models, so nothing is downloaded. Database tests use temporary
tables that are rolled back, and are skipped if PostgreSQL is not reachable.

### Search quality

```powershell
cd server; .\venv\Scripts\python.exe -m evaluation.run
```

This asks 24 fixed questions about nine made-up bakery files (164 passages) with the
real models, in temporary tables. Twenty questions have a known right passage, and
four cannot be answered from the files. The questions were written before the first
run and not changed after it. Result on 27 December 2026:

| | Right passage first | In the top 5 |
|---|---|---|
| With reranking (the default) | 19 of 20 | 20 of 20 |
| Without reranking | 18 of 20 | 20 of 20 |

- This is a small, tidy set, so expect less on many large, messy files. One question
  more or less is not a real difference, so it does not prove that reranking helps.
- **A low score does not mean a wrong passage.** All four unanswerable questions
  scored low, but so did four right answers whose question used other words than the
  file. So the app labels them "Not sure, check it", not as wrong.

**A larger test, with questions other people wrote:**

```powershell
cd server; .\venv\Scripts\python.exe -m evaluation.public
```

This uses [SQuAD 2.0](https://rajpurkar.github.io/SQuAD-explorer/) (CC BY-SA 4.0). It indexes
28 Wikipedia articles (1,796 passages) and asks 300 questions whose answer is in them. The
first run downloads 4 MB and takes about ten minutes. Result on 28 December 2026, where
chance alone can move a number by up to 5 points:

| | Right passage first | In the top 5 | In the top 25 |
|---|---|---|---|
| By meaning only | 69% | 87% | 95% |
| By keywords only | 75% | 89% | 97% |
| Both | 69% | 87% | 98% |
| **Both, reranked (the default)** | **83%** | **96%** | **98%** |

- **Reranking helps clearly:** 14 points more in first place. The right file came first for 99%.
- **It knows when a subject is missing.** For 100 questions about seven articles that were not
  indexed, 1 result was called closely related.
- **It does not know whether the answer is there.** For 100 trick questions, which fit an
  article but have no answer in it, 82 were called closely related. That means only that a passage
  is about the question, so read it before relying on it.
- Of the 51 times that another passage came first, 44 were also called closely related. Some of
  those do answer the question, but only the passage it was written for counts.
- The questions were written while looking at the text, which favours keywords. The articles
  are clean English text: this says nothing about scans, spreadsheets, code or other languages.

## Pros and cons

### Pros

- Embeddings run locally, and no chat model is needed on the server.
- Hybrid search finds both meaning and exact terms such as codes and IDs, and a
  local model reranks the results.
- Every result names its file, folder and, where known, page, row or heading.
- Exact counting and row queries answer what search alone cannot.
- Messy spreadsheets are cleaned without changing the original.
- The preview shows the original and what the AI reads.
- Project folders stay searchable as they change, and only changed text is embedded.

### Cons

- **No login or permissions.** Anyone who can reach the server can read, change
  and delete everything, and add any folder of the computer it runs on as a project.
  Run it only on your own machine; it answers only to `localhost` and `127.0.0.1`.
- **Secrets are only partly hidden.** Search, count, row, reading and cleaned-preview
  responses mask labelled secrets. The original file, the database and the
  Original preview do not.
- **Text sent to a cloud assistant leaves your machine**, even though embedding
  is local.
- **Header detection can be wrong,** and headers cannot yet be set by hand.
- **`/count` and `/rows` can differ** for Excel files uploaded before rows were
  saved: `/count` reads such a file instead, and `/rows` lists it as `not_loaded`.
- **Renaming or copying keeps the old file name inside the chunk text.**
- **`/count` slows down as files are added,** because it checks every row: about
  1.5 s for 9,500 Excel rows.
- **PDFs uploaded before page numbers were saved** show no page until they are
  uploaded again.
- **Reranking makes each search slower,** and a score is a model's opinion, not
  proof that the text answers the question.
- **Search quality is measured on clean text only:** 300 questions about Wikipedia articles and
  24 about made-up files, not on large, messy ones.
- **A closely related passage can lack the answer.** The label means that the passage is about the question.
- **Search quality on code is not measured,** and the models were made for ordinary text.
- A project with hours of recordings or video keeps the processor busy for hours when it is
  first opened, and a new picture waits until the video being read is done.
- Charts and drawings that are not stored as pictures, as in many PDFs, are not found.
- Speech is sometimes heard wrongly, above all names, rare words and noisy recordings.
- A server restart ends the reading of an uploaded recording or video, which must then be uploaded
  again. In a project folder it starts again by itself.
- Pictures are not described, so a question about their meaning can miss them.

## Plans

Nothing in this section is built yet.

### Next: more kinds of media

Pictures uploaded as single files, and those in PDF, Word and Excel files, are done; see
[Pictures](#pictures). So are [recordings](#recordings) and [videos](#videos), and all of these in
[project folders](#project-folders). What is left:

1. **Descriptions of pictures**, if they are still missed. On a 4-core laptop without a
   graphics card, `qwen3-vl:2b` was accurate but took about 100 seconds a picture, so it would
   run in the background. `moondream` took 22 seconds but made up facts, such as a customer's
   name on a receipt.

### Later: work on projects in the app

Projects can be searched, and their files moved, copied and deleted,
today, but not edited. The steps, in order:

1. A Projects app on the desktop, with a code viewer and editor. Saving writes to the
   real file, and only the changed text is embedded again.
2. Git buttons: clone, pull, status and changes. Clones go to `projects/`, outside
   `server/`, because the development server restarts when a Python file there changes.
3. A terminal, only if it is still missed. It needs a login first, because it could
   run any command on the computer.

### Before real production use

FolderMind is made for one person on one computer. For more users or much more data,
these gaps come first, most important at the top:

| Gap | Why it matters | What to do |
|---|---|---|
| No login or permissions | Anyone who can reach the server can see and delete everything | Add accounts, and check in every request and search what the user may see |
| Indexing runs inside the web server | A restart stops unfinished uploads, and large imports compete with searches | Move it to a separate worker with a queue that continues after a restart |
| Search quality is measured on clean text | Wikipedia articles and tidy, made-up files say little about messy ones | Test with realistic files without private data, including spreadsheets, scans and code |
| Search compares every chunk | Accurate and fast enough at about 7,000 chunks, but slower as they grow | Measure at a larger size, then tune a vector index and check that it still finds the best matches |
| No automatic tests on GitHub, monitoring or backups | Problems can go unnoticed and data can be lost | Run the tests on every push, record errors and slow searches, and back up the database and `storage/` together |

## Data

Demo it with made-up documents only.
