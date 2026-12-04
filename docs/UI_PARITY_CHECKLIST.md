# UI Parity Checklist

✅ = implemented and covered by an automated test (file in brackets). ☑️ = implemented, but needs a real Telegram client to verify (animations, rendering).

## Global rules
- ✅ HTML parse mode; user names are rendered as `<a href="tg://user?id=…">name</a>` (`bot/utils/helpers.py:mention`) [test_screens]
- ✅ Every reply quotes the message that triggered it through `reply_parameters` [test_handlers: start, settings, rename]
- ✅ Submenus open by **editing** the same message; Back edits it back to the parent menu [test_handlers::test_settings_navigation_edits_in_place]
- ☑️ Telegram's own cross-fade plays on edits
- ✅ Close deletes the menu and the `/settings` command; Skip & Continue deletes its prompt; a finished progress card is deleted [test_handlers, test_queue]
- ☑️ "Dust" delete animation (Telegram Android)
- ✅ `answer_callback_query` is the first API call for every button press; toggles and cycles show the toast "Updated ✅" [test_handlers]
- ✅ Filenames and video speed are wrapped in `<code>` so users can tap to copy them [test_screens]
- ✅ Colours: green = menu/tool buttons; red = every Close, Remove, Yes Reset, Cancel All, Delete; blue = ⚙️ Settings on the home screen, main actions (Process Now, Start All…), ♻️ Refresh [test_screens]
- ☑️ URL buttons show the ↗ corner arrow (drawn by Telegram)
- ✅ 2-column grid with full-width rows exactly as specified [test_screens]
- ✅ Edit throttling: at most one edit every `PROGRESS_INTERVAL` (3 s). "message is not modified" and RetryAfter are handled silently (`safe_edit`, `with_flood_wait`)
- ✅ Prompt timeouts: rename 120 s, add-bot 60 s, value prompts 60 s. On timeout the prompt is deleted and "Timeout ⏰" is posted, then deleted after 5 s [test_core::test_pending_timeout_fires_and_cancel]

## Command menu
- ✅ Free bot: /upgrade, /my_plan, /transfer and /addbot are removed; the other commands keep their order and descriptions; `/s` alias of `/status` [test_screens::test_command_menu_order]

## Screen 1 — /start (home screen)
- ✅ Exact text: greeting with the mention, "What I can do" (with `MAX_FILE_SIZE`), "How to start", and "Your stats: {done today} done today · {in queue} in queue" [test_screens::test_start_home_screen]
- ✅ `[🎬 Video Editor][📥 Downloader] / [📱 Social Media][📁 Google Drive] / [📦 Bulk Download][🔤 Fonts] / [⚙️ Settings (blue)][📋 My Queue] / [❓ Help][📊 Bot Status]`, no Close, no URL buttons [test_screens::test_start_home_screen]
- ✅ Every button edits the home message into its screen; ⬅️ Back returns home; Settings sub-menus come back to the home variant of Settings; Close on a screen opened from home shows home again instead of deleting it [test_editor_handlers::test_home_buttons_open_screens_in_place]
- ✅ /help is a short guide with one section per feature and `[⬅️ Back]` [test_screens::test_help_and_settings_from_home]
- ✅ "done today" counters are written to MongoDB when tasks finish [test_core::test_done_stats_and_tasks, test_queue]

## Screen 2 — /settings
- ✅ "Settings for {mention}" / "Default Upload is <b>…</b>" / "Using <b>OWNER|MY</b> token/config" [test_screens]
- ✅ Default Upload button shows the current value and cycles Gdrive API → Rclone → Telegram
- ✅ Grid: Watermark Tools | TG Tools, Cloud Tools | Extra Tools, Video Tools | PDF Tools, Sample Video | Screenshot
- ✅ Without custom settings, Import/Export | Intro Subs. With custom settings, Import/Export | Reset All, then a full-width Intro Subs [test_screens]
- ✅ Intro Audio (full width), Close (red)
- ✅ Reset All asks to confirm with "Yes, Reset" (red) / "Cancel", wipes the settings, then re-renders [test_screens::test_reset_confirm]
- ✅ OWNER becomes MY after the user imports their own config [test_screens::test_using_my_config]

## Screen 3 — TG Tools
- ✅ Exact 8-line status block [test_screens::test_tg_tools_text]
- ✅ "Send As Document" changes to "Send As Media" when the Upload Type is DOCUMENT [test_screens]
- ✅ Toggles (Equal Splits, Spoiler Effect, Caption Above Media) re-render in place
- ✅ Value prompts show the current value, an example, "Timeout: 60 Seconds" and `[Back][Remove (red)]`. The user's reply is deleted and the menu is edited back with the new value [test_handlers::test_value_input_flow]
- ✅ Split Size is validated, with a 4GB maximum when a premium session is configured and 1.95GB otherwise

## Screen 4 — Extra Tools
- ✅ Exact status block, including the indented Remove/Replace lines [test_screens]
- ✅ Remove/Replace Words sub-menu: Regex Method | Simple Method | Back | Close
- ✅ The AutoRename and Movie Template prompts list the variables

## Screen 5 — PDF Tools
- ✅ Exact status block; the PDF Tools button is the master toggle [test_screens]
- ✅ Tool toggles add or remove the tool from "Active Tools" and show a ✅ prefix when active [test_screens::test_pdf_tools_keyboard_and_ticks]
- ✅ Remove Pages `1,3,5-7`, Remove Keywords (comma list), Watermark text with opacity and position [test_media_integration::test_pdf_tools]
- ✅ Merge PDFs collects files until "Merge Now" is tapped, then opens Manual Rename Mode [test_handlers::test_pdf_merge_collects_until_merge_now, test_media_integration::test_pdf_tools]

## Screen 6 — Video Tools
- ✅ Exact status block, with Video Speed in `<code>` [test_screens]
- ✅ "Video Speed | Normal (1.0x)" cycles 0.5x → 0.75x → 1.0x → 1.25x → 1.5x → 2.0x
- ✅ Keep and swap tracks with ffmpeg `-map … -c copy` (no re-encode) [test_media_integration::test_video_passes]

## Additional screens (same pattern, `[Back][Close]` last row)
- ✅ Watermark Tools, Cloud Tools (+ rclone remote picker), Sample Video, Screenshot, Import/Export, Intro Subs, Intro Audio [test_screens::test_other_screens_follow_pattern]

## Flow A — Manual Rename Mode
- ✅ Exact text, no keyboard, quotes the file [test_handlers::test_rename_flow_starts_task_immediately]
- ✅ An invalid name gets "❌ Invalid filename. Please include a valid extension." and the bot keeps waiting
- ✅ When an AutoRename or Movie template applies, the prompt is skipped [test_handlers::test_autorename_skips_prompt]

## Flow B — removed
- ✅ The "custom Telegram bot" prompt never appears: the task starts right after the filename (or straight away where there is no filename step), in every flow — rename, links, social, Drive, bulk, editor [test_handlers::test_rename_flow_starts_task_immediately]
- ✅ /addbot, stored bot tokens and the `addbot` deep link are gone; a migration deletes old tokens [test_core::test_migration_drops_plans_and_custom_bots_and_is_idempotent]
- ✅ No "Premium / Upgrade / Subscription / Stars" text anywhere [test_screens::test_no_paid_or_custom_bot_text_anywhere]

## Flow C — Progress card
- ✅ `<b>Tasks: n/max</b>`, a numbered block per task, a 12-cell ■/□ bar with one decimal, Processed, Size, Speed, ETA ("-" when unknown), Elapsed, Upload, Engine, User, and a Cancel Task deep link [test_progress::test_progress_card_snapshot]
- ✅ The Engine line shows `TDLib v…` with the local Bot API server and `Bot API` in cloud mode (`USE_LOCAL_BOT_API=false`). Every other card line is identical in both modes, because Pyrofork reports progress either way [test_cloud_mode]
- ✅ `[♻️ Refresh]` (blue) re-renders, or shows the "Please wait…" toast when pressed within 3 s
- ✅ On finish the card is deleted and the file is sent as a reply to the original, with caption, thumbnail, spoiler, caption-above-media, document/media mode and Upload Chat copy applied [test_queue]
- ✅ On error the card is edited to "❌ Task Failed: {reason}" with `[Close]` [test_queue::test_failure_edits_card]
- ✅ The Cancel Task deep link cancels the task [test_queue::test_cancel_via_deep_link]

## Other commands
- ✅ /list with per-task Cancel buttons and Cancel All (red); /clearall shows "✅ Cleared. You can send files again." [test_handlers]
- ✅ /status and /s (with the global limits), /mediainfo (Telegraph), /thumb with Delete (red), /features, /help, /privacy
- ✅ Owner commands: /broadcast, /stats, /ban, /unban, /restart, /logs, /platforms, /cookies, /update_ytdlp

---

# Upgrade: Video Editor + Advanced Downloader

## Changes to existing screens (old lines and buttons unchanged)
- ✅ /start: replaced by the home screen (see Screen 1)
- ✅ Command menu: `/edit /dl /social /gdrive /bulk /fonts` appended with the specified descriptions [test_screens::test_command_menu_order]
- ✅ Extra Tools: `File Mode is <b>Rename</b>` added as the last line, plus a `File Mode | Rename` button (cycles Rename → Editor → Ask) above `[Back][Close]` [test_screens::test_extra_tools_text/keyboard]
- ✅ File Mode = Rename (default) leaves Manual Rename Mode unchanged; non-media files are never sent to the editor [test_editor_handlers::test_file_mode_editor_opens_editor_and_rename_mode_unchanged]
- ✅ Watermark Tools: an `Auto-apply to every video` toggle (✅ when on) burns the saved text-watermark preset into renamed videos [test_editor_queue::test_auto_preset_watermark_in_rename_flow]
- ✅ Progress card: in the Processing stage an extra `<b>Encode:</b> 24.0 fps · 2.15x` line appears under the bar; HLS downloads show `<b>Segments:</b> n/total`. Every other card line is identical, and when no stats are available the card is exactly as before [test_progress (unchanged snapshot), test_editor_queue::test_card_detail_lines]

## File Mode = Ask: quick card
- ✅ Quotes the file; `[✏️ Rename][🎬 Video Editor] / [🎵 Extract Audio][✂️ Split] / [Close (red)]`; Rename continues with the original Flow A [test_editor_handlers::test_file_mode_ask_shows_quick_card_then_rename]

## Video Editor (main screen)
- ✅ Exact header: `🎬 Video Editor for {mention}`, File (`<code>`), Duration + Size, Video codec WxH fps, Audio codec ch lang + Subtitles, Pending edits (numbered list or `None`) [test_editor_handlers::test_editor_stack_edits_and_process_now]
- ✅ 2-column grid of the 20 tools in the specified order, `▶️ Process Now` (blue, full width), `[🗑 Clear Edits][Close (red)]` [test_editor_spec::test_layouts_reference_valid_choices_and_inputs]
- ✅ Opens quoting the user's video (`/edit` as a reply, File Mode Editor, or the quick card)
- ✅ Tool menus edit in place; Back returns to the main screen; choices are ticked ✅; `🗑 Remove This Edit` (red) when active, `✅ Add To Edits` (blue) when not; toggles and choices show the "Updated ✅" toast
- ✅ Value prompts: `Send <b>…</b> for {mention}`, Current, Example, a note, `Timeout: 60 Seconds`, `[Back][Remove (red)]`. Invalid replies are deleted and a 5-second error is shown [test_editor_handlers]
- ✅ Merge collecting card: numbered list, `[⬆ n][⬇ n][❌ n]` per item, `Merge Now` (blue), `Cancel` (red), `Timeout: 300 Seconds`
- ✅ Font picker from Text Watermark and Subtitles: 8 per page, `◀ n/N ▶`, fonts with Sinhala marked සි, `➕ Upload Font`
- ✅ Resolution: choosing a size above the video asks for `Allow upscale` first (alert) [test_editor_handlers::test_editor_upscale_needs_confirmation_and_watermark_preset_saved]
- ✅ Process Now: validates every edit and the plan limits (alert toasts), then `✅ Added to the queue.`, deletes the menu, and the job runs on the normal progress card [test_editor_handlers, test_editor_queue::test_editor_task_end_to_end]
- ✅ Callback data ≤ 64 bytes for every tool menu (btn() asserts) [test_editor_spec]

## /fonts
- ✅ `🔤 Fonts for {mention}` / `<b>Selected:</b> …` / `<b>Your fonts:</b> n   <b>Bot fonts:</b> m`; `[➕ Upload Font][👁 Preview] / [📚 Bot Fonts][🗂 My Fonts] / [Back][Close (red)]` [test_editor_handlers::test_fonts_screen]
- ✅ Lists: 8 per page with `◀ 1/3 ▶`; tapping a font sends its preview photo with `[✅ Use This Font]` (blue), `🗑 Delete` (red, own fonts) and `Close`
- ✅ Preview text `සිංහල අකුරු · Sinhala · ABC abc 123`, rendered with shaping [test_fonts::test_preview_card]
- ✅ Upload prompt with `Timeout: 60 Seconds`; .ttf/.otf only, ≤10 MB, ≤20 per user, checked with fontTools [test_fonts::test_inspect_and_validate]
- ✅ Sinhala renders like the reference image and doesn't look like a font with no Sinhala letters (empty boxes); shaping puts vowel signs in the right place [test_fonts]
- ☑️ How the preview photo looks in Telegram clients

## Downloader
- ✅ Home: exact text (Supported list, Upload to); `[🔗 Direct / m3u8][📱 Social Media] / [📁 Google Drive][📦 Bulk Download] / [⚙️ Downloader Settings] / [Close (red)]` [test_editor_handlers::test_downloader_home_and_settings]
- ✅ From /start it opens as a new message quoting the welcome; inside menus it edits in place
- ✅ Social submenu `[📘 Facebook][🎵 TikTok] / [📌 Pinterest][🌐 Other (yt-dlp)] / [Back][Close]`; platform prompts end with `Timeout: 120 Seconds`
- ✅ Downloader Settings: the exact 6-line screen; Default Quality / Connections / Use aria2c / Bulk Mode cycle, Auto Rename / Send Caption toggle; `[Back][Close]` [test_editor_handlers]
- ✅ Links sent in a plain message are detected automatically; a direct link → Manual Rename Mode with the decoded (Sinhala) name → task [test_editor_handlers::test_direct_link_auto_detect_rename_then_task]
- ✅ Quality picker: one button per option (`1080p · 4.2 Mbps · ~650MB`), `🎵 Audio only`, `Cancel` (red) [test_downloader::test_hls_master_and_quality_picker]
- ✅ DRM message: `🔒 This stream is DRM protected and can't be downloaded.` [test_downloader::test_hls_drm_detection]
- ✅ Drive folder card: `✅ name · size` toggles, `[Select All][Select None]`, `⬇️ Download Selected` (blue), pages, `Cancel` (red)
- ✅ Bulk card: the exact text (Links found with per-type counts, Upload to, duplicates); `▶️ Start All` (blue), `🎚 Quality: Best ▾`, `🗂 Mode: One by one ▾`, `📋 Show List`, `Cancel` (red) [test_editor_handlers::test_bulk_card_and_start]
- ✅ Summary: `✅ n done · ❌ n failed`, failed links in `<code>`, `🔁 Retry Failed` (blue) + `Close` [test_editor_handlers::test_bulk_card_and_start]
- ☑️ Facebook / TikTok / Pinterest results depend on the live sites and yt-dlp's extractors


---

# Update: free bot, home screen, original captions & thumbnails, platform switches

## Downloader Settings
- ✅ Platform lines first: `Facebook is <b>ON</b>` … `Direct / m3u8 is <b>ON</b>` (`OFF (admin)` when the owner turned it off), then the existing lines, then `Original Caption is <b>True</b>` and `Ask Filename For Links is <b>False</b>` [test_editor_handlers::test_downloader_home_and_settings]
- ✅ `[📘 Facebook: ✅ ON][🎵 TikTok: ✅ ON] / [📌 Pinterest: ✅ ON][📁 Gdrive: ✅ ON] / [🔗 Direct/m3u8: ✅ ON]`, each toggles in place (❌ OFF) [test_editor_handlers::test_platform_switches]
- ✅ A platform that is off shows `🚫 {Platform} (Off)` on the Downloader / Social menus; its links get "❌ {Platform} downloads are turned off. Turn it on in Downloader Settings." with `[⚙️ Open Settings]`; owner-wide switches say "turned off by the admin" [test_editor_handlers::test_platform_switches]
- ✅ /platforms (owner): the same switches, stored globally

## Links without questions
- ✅ Direct, Drive and m3u8 links start with the source's name (Sinhala kept); "Ask Filename For Links" brings back Manual Rename Mode for links only [test_editor_handlers::test_direct_link_starts_with_the_source_name]
- ✅ Facebook / TikTok / Pinterest: no filename, caption or quality question; filename from the post title/description (60 chars) or `{platform}_{id}` [test_free_update::test_social_names_captions_thumbnails]
- ✅ Original caption exactly as posted; split at 1024 characters on a word boundary with the rest sent as a reply under the media; `{original_caption}` in TG Tools templates [test_free_update::test_social_post_arrives_with_original_caption_and_thumbnail, test_split_caption_at_word_boundary, test_build_caption_original_and_template]
- ✅ TikTok slideshows: album with the caption on the first photo, then the audio [test_free_update::test_tiktok_slideshow_album_then_audio]
- ☑️ Real Facebook / TikTok / Pinterest metadata (depends on yt-dlp and the live sites)

## Videos "as uploaded"
- ✅ send_video + supports_streaming + real duration/width/height (both the Bot API and Pyrofork paths), unless Send As Document
- ✅ moov after mdat → `+faststart` remux without re-encoding; MKV → MP4 remux for social/streams; VP9/Opus → H.264/AAC only when needed [test_free_update::test_faststart_remux_and_reencode]
- ✅ Thumbnail: /thumb → source thumbnail (yt-dlp, Drive `=s1280`, m3u8 poster) → frame at 10% skipping black frames; JPEG ≤ 320 px, ≤ 200 KB [test_free_update::test_frame_thumbnail_skips_black_start]
- ☑️ How the thumbnail and inline playback look in Telegram clients

## Robustness
- ✅ Old/expired buttons answer "This menu has expired, send /start" [test_editor_handlers::test_expired_buttons_answer_instead_of_failing]
- ✅ Double taps never start a task twice (handler guards + debounce middleware) [test_editor_handlers::test_double_tap_process_now_starts_one_task, test_free_update::test_callback_debounce_drops_second_tap, test_handlers]
- ✅ /clearall resets prompts, rename, PDF/video merge, editor sessions, quality pickers, Drive selections, bulk cards and font uploads [test_editor_handlers::test_clearall_resets_editor_bulk_and_prompts]
- ✅ Cancel during Download / Processing / Upload cleans the temp folder [test_free_update::test_cancel_in_every_stage_cleans_up]
- ✅ Sinhala names survive rename → upload → caption [test_free_update::test_sinhala_name_survives_rename_upload_and_caption]
