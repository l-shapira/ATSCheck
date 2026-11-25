# PDF / DOCX Output Plan (ATS-safe resume rendering)

Status: plan, not yet implemented. Written 2026-10-02.
Scope: how the checker's "master" resume text becomes the files a person uploads, and how we prove the file parses.

## 1. Principle

The plain-text resume (`output/*.txt`) is the authoritative artifact and the thing the scorer reads.
The DOCX and PDF are *renderings* of it. A rendering is only accepted if text extracted back out of it matches
the source text (gate G1 below). Layout is never allowed to change content.

## 2. Format decision

| Question | Decision | Why |
|---|---|---|
| Which files | Produce **both** DOCX and a text-based PDF from one source | Sources disagree on which is safer: DOCX has the highest parse compatibility and parses more reliably than PDF in iCIMS; Greenhouse and Lever parse PDF reliably and PDF is common. Follow each portal's stated preference; if none, DOCX. |
| PDF origin | Text PDF only (exported from a word processor or a PDF library that writes real text) | Canva/Photoshop/InDesign-flattened/scanned PDFs carry no extractable text, so an ATS sees a blank page |
| "Print to PDF" | Avoid. Use native export or a library | Print-to-PDF flattens structure tags (accessibility/reading order) |

## 3. Layout specification

Values are chosen inside the ranges the sources give. "Range" shows the spread across sources.

| Item | Spec | Range in sources | Notes |
|---|---|---|---|
| Paper | US Letter 8.5 x 11 in (A4 only for non-US) | Letter US/CA, A4 intl | Wrong page size can shift margins or clip text |
| Margins | 0.75 in all sides | 0.5 to 1.0 (never below 0.5) | 0.75 leaves room for a 2-page senior resume |
| Body font | **Calibri 11 pt** (fallback Arial 10.5-11) | 10 to 12 pt | See fonts below |
| Name | 20 pt bold | 18 to 22 | |
| Section headings | 14 pt bold, ALL CAPS, standard names | 14 to 16 | Work/Professional Experience, Education, Skills, Certifications, Summary |
| Line spacing | 1.1 | 1.0 to 1.15 | Set once in styles; no blank-line spacing |
| Space after entry/paragraph | 6 pt (bullets 2-3 pt) | 4 to 10 pt | |
| Space above section heading | 12 pt | 10 to 12 pt | |
| Columns | Single column only | all sources | No tables, text boxes, sidebars, graphics, icons, progress bars |
| Header/footer | Empty. Name and contact in the page body | all sources | Parsers skip header/footer layers |
| Bullets | Standard round bullet or hyphen | round, dash, asterisk | See open decision D1 |
| Dates | `MMM YYYY - MMM YYYY` / `Present` | MM/YYYY or MMM YYYY | Already enforced by the checker |
| Length | 2 pages max (30 years' experience) | 1-2 pages for 10+ yrs | |
| Contact | Plain text with labels where useful ("Phone:", "Email:"); no icons | | |
| Characters | ASCII punctuation; no smart quotes, em dashes, emoji, dingbats, math symbols | | |

### Fonts
- **Calibri** parsed at 97-100% across all five engines in one vendor test; **Arial** 96-100%; Verdana 95-99%.
- Times New Roman and Georgia dropped on Taleo (87% and 85%) in the same test.
- **Garamond** is silently substituted to Times New Roman in 3 of 5 engines, which shifts line breaks. Do not use.
- **Size**: 9 pt extracted at 84%, 10 pt 96%, **11 pt 99%**, 12 pt 98%. Never below 10 pt.
- No script, decorative, or icon fonts. One font family for the whole document.
- Ligatures: disable fi/fl ligatures or normalize U+FB00 to U+FB06 back to letters, or "proficient" can extract as "pro cient".

## 4. Build pipeline

1. **Source**: master `.txt` (already scored; no [PLACEHOLDER] brackets left, enforced by gate G6).
2. **Structure pass**: parse into sections via the existing `parse.section()`; map to styles (Name, Contact, Heading, EntryTitle, Bullet, Body). Content is never reordered or reworded here.
3. **DOCX build** (python-docx): paragraph styles carry all spacing and fonts. Bullets via real list numbering. Set document title and author. No tables, no text boxes, nothing in header/footer.
4. **PDF build**: export the DOCX through Word automation if Word is installed (keeps tags and embedded fonts). Fallback: a PDF library (reportlab) with Calibri/Arial TTF registered and the same style values. Open decision D2 picks the primary.
5. **Verify** (section 5). Any failed gate blocks release and names the failing check.
6. **Naming**: `FirstName_LastName_Resume.pdf` / `.docx`. (A common convention; the sources give no naming rule.)

## 5. Verification gates (all must pass)

| Gate | Check | Pass criterion |
|---|---|---|
| G1 text concordance | Extract the PDF with pdfplumber and the DOCX with python-docx; normalize whitespace; compare to the source `.txt` | 100% of source lines present, same order; token-level diff empty |
| G2 no image-only content | Every page has a text layer; zero images; fewer than 30 characters on a page counts as a fail | 0 pages below threshold, 0 images |
| G3 reading order | Extracted order of section headings equals the source order; no column interleaving | identical heading sequence |
| G4 font audit | List fonts used in the PDF | one family, size at least 10 pt, family in {Calibri, Arial}; no substitution warnings |
| G5 geometry | Measure the character bounding boxes with pdfplumber | margins 0.75 in plus or minus 0.05; nothing in header/footer bands; page count at most 2 |
| G6 hygiene | Text scan | no non-ASCII bullets or smart quotes, no `[` placeholder brackets, no spaced-out letters ("M a n"), no ligature code points, no white or hidden text (text color equals background) |
| G7 score parity | Run the ATS scorer on the extracted PDF text and on the source | final scores identical; any drop means the render lost content |
| G8 copy test | Copy/paste simulation: extracted text is readable in order | spot check passes |
| G9 searchability | `searchable.verify()`: text layer present, /ToUnicode on every font, no spaced-out letters, no NULL/replacement characters, no ligature code points | all pass; image-only input is OCR'd then re-verified |

## 6. Where it plugs into the checker

- New module `ats_checker/render.py` with `to_docx()`, `to_pdf()`, and `verify()` implementing G1-G8.
- New CLI command `ats render RESUME --jd JD [--out DIR]` that scores first, refuses to render if placeholders remain, then writes both files and prints the gate results.
- The existing format check (F) is reused for G6 and extended with G2/G4/G5 for uploaded PDFs, so the checker can also grade a PDF someone else made.

## 7. Decisions

- **D1 bullet glyph (decided)**: the round bullet (U+2022) is allowed. The checker no longer penalizes it; decorative bullets (square, circle, arrow-like symbols) are still flagged. Done in `parse.py` / `scoring.py`.
- **D2 searchability (decided)**: every export, and every PDF the checker is given, must pass `searchable.verify()` (gate G9). A normal text PDF is not automatically searchable: it depends on how it was made. `ats_checker/searchable.py` is a Python port of the LitEx design (`E:\claude\litex\Services\Ocr`). Command: `ats searchable PATH [--check-only] [--out DIR]`.
  - Classifies native text / OCR text layer / image only (read-only).
  - Verifies a Unicode map (/ToUnicode) on every font, extractable text, no letter-by-letter spacing, no replacement or NULL characters, no ligature code points.
  - OCR (Tesseract + invisible text layer on a real embedded TrueType font) is only the rescue path for a PDF with no text at all. Originals are never modified; output goes to a new folder.
  - Our own renders must pass without OCR, because we write real text. Fonts embedded for the PDF must be real TrueType (Calibri/Arial) so the Unicode map exists.
- **D3 which file is primary (open)**: sources I found say DOCX is the safer default and PDF when the posting asks or says nothing (one benchmark: DOCX parsed 100% on all platforms, PDF 85-98%: Workday 98, Greenhouse 95, Lever 90, iCIMS 85). I found no source saying portals now default to PDF; if that is your experience, tell me and the primary flips. Either way both files are rendered every time, so this only decides which one is labeled "submit this".
- **D4 PDF engine (decided: Word)**: PDFs are exported by Microsoft Word through COM (`ats_checker/render.py`, `ats render MASTER.txt --jd JD --out DIR`), with document-structure tags on and PDF/A off. Built and run 2026-10-03: all gates G1-G7 and G9 pass on the Accenture master (2 pages, Calibri 11 pt, 0.75 in margins, line spacing 1.05).
  - Word writes plain Latin text as simple TrueType fonts with a standard WinAnsi encoding and no /ToUnicode map. That still maps to Unicode, so `searchable.py` accepts it; composite (Type0) fonts must still carry /ToUnicode. Not yet checked in Acrobat or a real ATS upload.
  - Line spacing was lowered from 1.1 to 1.05 (inside the researched 1.0-1.15 range) to fit two pages.

## 8. Evidence quality (read this)

- Most sources are vendor and career-advice blogs, not independent studies. Their numbers vary.
- The font and font-size percentages come from one vendor's test (reported as 2,800 resumes on 5 ATS engines, May 2026). I could not verify the test method, so treat the exact percentages as indicative only. The direction (Calibri/Arial safe, under 10 pt bad, decorative fonts bad) agrees across several sources.
- Real ATS behavior is not public. Gates G1-G3 and G7 test our own output rather than trusting the claims.
- Not found in any source: file-size limits, exact filename rules, date-format rules. Those items above are marked as conventions.
- Contradictory claims exist on font embedding (one source says standard fonts need no embedding, another says incomplete embedding garbles text). The plan does not take sides; gate G1 tests the real file.

## 9. Sources

- [ATS Resume Font Size, Margins & Paper Size (2026 Spec Sheet), atsresumeai.com](https://www.atsresumeai.com/blog/ats-resume-formatting-guide)
- [Best Resume Fonts 2026: 12 Tested on 5 ATS Engines, resumeoptimizerpro.com](https://resumeoptimizerpro.com/blog/ats-friendly-resume-fonts-and-styles)
- [5 Critical ATS Resume Formatting Mistakes to Avoid in 2026, Jobscan](https://www.jobscan.co/blog/ats-formatting-mistakes/)
- [ATS-Friendly Fonts, Margins & Line Spacing (2026): Safe Defaults](https://www.top10impact.com/apps/resumefix-ai/articles/ats-friendly-fonts-margins-line-spacing)
- [Best Resume Font Size and Spacing 2026, ForgeResume](https://forgeresume.org/blog/best-resume-font-size-and-spacing-2026/)
- [ATS Resume Margins: 2026 Standard (0.5-1 Inch), ResumeMate](https://www.resumemate.io/blog/resume-margins-standard-size-for-ats-readability/)
- [Resume Margins: The Right Size, and When to Shrink Them (2026), atsresumeai.com](https://www.atsresumeai.com/blog/resume-margins)
- [Resume Spacing: Line Spacing and White Space Rules, Resume.io](https://resume.io/blog/resume-spacing)
- [Resume Line Spacing, Teal](https://www.tealhq.com/post/resume-line-spacing)
- [Resume File Format: PDF vs DOCX for ATS (2026), cv4me.pro](https://cv4me.pro/blog/resume-file-format-pdf-vs-docx)
- [DOCX vs PDF Resume: What ATS systems actually parse in 2026, RoleWorth](https://roleworth.com/guides/docx-vs-pdf-resume)
- [Can ATS Read PDF Resumes? 2026 Format Guide, Smallpdf](https://smallpdf.com/blog/do-applicant-tracking-systems-prefer-resumes-in-pdf-format)
- [PDF vs DOCX Resume: Why PDF Fails ATS Parsing (2026 Data), resumeoptimizerpro.com](https://resumeoptimizerpro.com/blog/why-not-to-use-pdf)
- [11 Characters That Silently Break ATS, airesume.guru](https://airesume.guru/blog/special-characters-that-break-ats-what-to-avoid-on-your-resume)
- [How ATS Reads Headers and Footers, hireflow.net](https://hireflow.net/blog/how-ats-reads-headers-and-footers)
- [How Workday, Taleo, Greenhouse and iCIMS Actually Parse Your Resume, jd2cv.uk](https://jd2cv.uk/blog/how-workday-taleo-greenhouse-icims-parse-resumes)
- [iCIMS Resume Format Guide, resumeoptimizerpro.com](https://resumeoptimizerpro.com/blog/icims-resume-format-guide)
- [Greenhouse ATS Resume Guide, resumeoptimizerpro.com](https://resumeoptimizerpro.com/blog/greenhouse-ats-resume-guide)
- [Lever ATS Resume Guide, resumeoptimizerpro.com](https://resumeoptimizerpro.com/blog/lever-ats-resume-guide)
- [Reading Order, Boise State accessibility](https://www.boisestate.edu/accessibility/create-accessible-documents/reading-order/)
- [How long should a resume be, ResumeHelp](https://www.resumehelp.com/career-blog/how-long-should-a-resume-be)
- [Can a Resume Be Two Pages?, Resume Worded](https://resumeworded.com/can-a-resume-be-two-pages-key-advice)
