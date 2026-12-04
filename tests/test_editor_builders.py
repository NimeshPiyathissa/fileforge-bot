"""Exact ffmpeg argument lists produced by every editor tool builder and by the combined pipeline."""
import pytest

from bot.services.editor import (
    audio_tools, compress, convert, crop, extract_audio, fade, gif, merge, metadata, resolution, rotate,
    screenshots, speed, split, subtitles, trim, watermark,
)
from bot.services.editor.graph import Ctx, Graph
from bot.services.editor.pipeline import build_main, build_pre, check_edits, main_edits
from bot.services.editor.spec import EditError, defaults
from bot.services.video import MediaInfo


def info(w=1920, h=1080, dur=120.0, audio=1, subs=0, vcodec="h264", acodec="aac", fps="25/1"):
    streams = [{"index": 0, "codec_type": "video", "codec_name": vcodec, "width": w, "height": h,
                "avg_frame_rate": fps, "pix_fmt": "yuv420p"}]
    for i in range(audio):
        streams.append({"index": 1 + i, "codec_type": "audio", "codec_name": acodec, "sample_rate": "48000",
                        "channels": 2, "tags": {"language": "eng"}})
    for i in range(subs):
        streams.append({"index": 1 + audio + i, "codec_type": "subtitle", "codec_name": "subrip"})
    return MediaInfo({"streams": streams, "format": {"duration": str(dur)}})


def ed(tool, **kw):
    p = defaults(tool)
    p.update(kw)
    return p


def ctx(**kw):
    base = dict(src="in.mp4", info=info(), stem="Clip", src_ext="mp4")
    base.update(kw)
    return Ctx(**base)


ENC = ["-c:v", "libx264", "-preset", "veryfast"]


# ---------------------------------------------------------------------------- combined pipeline
def test_trim_fast_is_a_stream_copy():
    b = build_main({"trim": ed("trim", ranges=[[90, 300]])}, ctx())
    assert not b.encodes and b.duration == 30
    assert b.steps[0].args == ["-ss", "90", "-t", "30", "-i", "in.mp4", "-map", "0:v?", "-map", "0:a:0", "-c", "copy",
                               "-movflags", "+faststart", "out.mp4"]


def test_keep_multiple_fast_cuts_and_joins_copies():
    b = build_main({"trim": ed("trim", mode="multi", ranges=[[10, 50], [120, 180]])}, ctx(info=info(dur=200)))
    assert [s.args for s in b.steps] == [
        ["-ss", "10", "-i", "in.mp4", "-t", "40", "-map", "0:v?", "-map", "0:a?", "-c", "copy",
         "-avoid_negative_ts", "make_zero", "seg01.mp4"],
        ["-ss", "120", "-i", "in.mp4", "-t", "60", "-map", "0:v?", "-map", "0:a?", "-c", "copy",
         "-avoid_negative_ts", "make_zero", "seg02.mp4"],
        ["-f", "concat", "-safe", "0", "-i", "seg_list.txt", "-map", "0:v?", "-map", "0:a?", "-c", "copy", "out.mp4"],
    ]
    assert b.lists == {"seg_list.txt": ["seg01.mp4", "seg02.mp4"]}
    assert b.duration == 100


def test_trim_accurate_with_compress_is_one_encode():
    b = build_main({"trim": ed("trim", ranges=[[90, 300]], accurate=True), "compress": ed("compress", preset="small")},
                   ctx())
    assert len(b.steps) == 1 and b.steps[0].encode
    assert b.steps[0].args == ["-ss", "90", "-t", "30", "-i", "in.mp4", "-map", "0:v:0", "-map", "0:a:0", *ENC,
                               "-crf", "28", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                               "-movflags", "+faststart", "out.mp4"]


def test_watermark_compress_fade_share_one_filter_graph():
    b = build_main({"wmtext": ed("wmtext", text="x"), "compress": ed("compress"), "fade": ed("fade")},
                   ctx(assets={"wm_text": "wm_text.png"}))
    assert len(b.steps) == 1
    assert b.steps[0].args == [
        "-i", "in.mp4", "-i", "wm_text.png", "-filter_complex",
        "[0:v:0][1:v]overlay=x='W-w-24':y='H-h-24'[v1];"
        "[v1]fade=t=in:st=0:d=1,fade=t=out:st=119:d=1[v2];"
        "[0:a:0]afade=t=in:st=0:d=1,afade=t=out:st=119:d=1[a3]",
        "-map", "[v2]", "-map", "[a3]", *ENC, "-crf", "24", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", "out.mp4"]


def test_convert_to_mkv_remuxes():
    b = build_main({"convert": ed("convert", fmt="mkv")}, ctx())
    assert b.steps[0].args == ["-i", "in.mp4", "-map", "0:v?", "-map", "0:a:0", "-c", "copy", "-map", "0:s?",
                               "-map", "0:t?", "-c:s", "copy", "out.mkv"]


def test_convert_to_webm_reencodes_vp9_opus():
    b = build_main({"convert": ed("convert", fmt="webm")}, ctx())
    args = b.steps[0].args
    assert args[args.index("-c:v") + 1] == "libvpx-vp9" and args[args.index("-c:a") + 1] == "libopus"
    assert args[-1] == "out.webm" and b.encodes


def test_rotate_is_metadata_only_and_remove_metadata():
    b = build_main({"rotate": ed("rotate", rot=90), "meta": ed("meta")}, ctx())
    assert b.steps[0].args == ["-display_rotation:v:0", "270", "-i", "in.mp4", "-map", "0:v?", "-map", "0:a:0",
                               "-c", "copy", "-map_metadata", "-1", "-map_metadata:s:v", "-1", "-map_metadata:s:a",
                               "-1", "-map_chapters", "-1", "-fflags", "+bitexact", "-movflags", "+faststart",
                               "out.mp4"]


def test_rotate_uses_transpose_without_metadata_support():
    b = build_main({"rotate": ed("rotate", rot=90)}, ctx(display_rotation=False))
    assert "[0:v:0]transpose=1[v1]" in b.steps[0].args


def test_crop_centre_and_no_upscale():
    b = build_main({"res": ed("res", h=720), "crop": ed("crop", aspect="9:16", mode="crop")}, ctx())
    assert b.steps[0].args[:4] == ["-i", "in.mp4", "-filter_complex", "[0:v:0]crop=608:1080:(iw-608)/2:(ih-1080)/2[v1]"]


def test_blurred_background_graph():
    b = build_main({"crop": ed("crop", aspect="9:16", mode="blur")}, ctx())
    assert b.steps[0].args[3] == (
        "[0:v:0]split=2[v1][v2];"
        "[v1]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=20:2[v3];"
        "[v2]scale=1080:1920:force_original_aspect_ratio=decrease[v5];"
        "[v3][v5]overlay=(W-w)/2:(H-h)/2,setsar=1[v4]")


def test_speed_chains_atempo():
    b = build_main({"speed": ed("speed", speed=3.0)}, ctx())
    assert b.steps[0].args[3] == "[0:v:0]setpts=PTS/3[v1];[0:a:0]atempo=2,atempo=1.5[a2]"
    assert b.duration == 40 and "-sn" in b.steps[0].args


def test_audio_filters_keep_video_copied():
    b = build_main({"atools": ed("atools", volume=150, normalize=True)}, ctx())
    assert b.steps[0].args == ["-i", "in.mp4", "-filter_complex",
                               "[0:a:0]volume=1.5,loudnorm=I=-16:TP=-1.5:LRA=11[a1]", "-map", "0:v?", "-map", "[a1]",
                               "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "out.mp4"]


def test_convert_mp3_audio_only():
    b = build_main({"convert": ed("convert", fmt="mp3")}, ctx())
    assert b.steps[0].args == ["-i", "in.mp4", "-map", "0:a:0", "-vn", "-c:a", "libmp3lame", "-b:a", "192k", "out.mp3"]


def test_target_size_two_pass():
    b = build_main({"compress": ed("compress", preset="target", target=50 * 1024 * 1024)}, ctx(two_pass=True))
    p1, p2 = (s.args for s in b.steps)
    rate = ["-b:v", "3198k", "-maxrate", "4797k", "-bufsize", "6396k", "-pix_fmt", "yuv420p"]
    assert p1 == ["-i", "in.mp4", "-map", "0:v:0", "-map", "0:a:0", *ENC, *rate, "-pass", "1", "-passlogfile",
                  "passlog", "-an", "-sn", "-f", "null", "-"]
    assert p2 == ["-i", "in.mp4", "-map", "0:v:0", "-map", "0:a:0", *ENC, *rate, "-pass", "2", "-passlogfile",
                  "passlog", "-c:a", "copy", "-movflags", "+faststart", "out.mp4"]


def test_target_size_single_pass_when_plan_disallows():
    b = build_main({"compress": ed("compress", preset="target", target=50 * 1024 * 1024)}, ctx(two_pass=False))
    assert len(b.steps) == 1 and "-pass" not in b.steps[0].args


def test_hardware_encoder():
    b = build_main({"compress": ed("compress", preset="high")}, ctx(hw="on", hw_by_codec={"h264": "h264_nvenc"}))
    assert b.steps[0].args == ["-i", "in.mp4", "-map", "0:v:0", "-map", "0:a:0", "-c:v", "h264_nvenc", "-preset",
                               "p4", "-rc", "vbr", "-cq", "20", "-b:v", "0", "-pix_fmt", "yuv420p", "-c:a", "copy",
                               "-movflags", "+faststart", "out.mp4"]


def test_burn_subtitles_with_fast_seek_shift():
    b = build_main({"subs": ed("subs", mode="burn", file={"x": 1}), "trim": ed("trim", ranges=[[10, 20]])},
                   ctx(assets={"subs": "subs.srt", "sub_family": "Noto Sans Sinhala"}))
    assert b.steps[0].args[:7] == [
        "-ss", "10", "-t", "10", "-i", "in.mp4", "-filter_complex"]
    assert b.steps[0].args[7] == (
        "[0:v:0]setpts=PTS+10/TB,subtitles=subs.srt:fontsdir=subfonts:charenc=UTF-8:force_style='FontName=Noto Sans "
        "Sinhala,FontSize=24,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=0,"
        "Alignment=2,MarginV=28',setpts=PTS-STARTPTS[v1]")


def test_soft_subtitles_added_without_reencode():
    b = build_main({"subs": ed("subs", mode="soft", file={"x": 1})}, ctx(assets={"subs": "subs.srt"},
                                                                         info=info(subs=1)))
    assert b.steps[0].args == ["-i", "in.mp4", "-i", "subs.srt", "-map", "0:v?", "-map", "0:a:0", "-c", "copy",
                               "-map", "0:2", "-c:s", "mov_text", "-map", "1:0", "-c:s:1", "mov_text",
                               "-metadata:s:s:1", "language=sin", "-disposition:s:1", "default",
                               "-movflags", "+faststart", "out.mp4"]


def test_track_remove_and_default():
    b = build_main({"atools": ed("atools", remove=0, default=2)}, ctx(info=info(audio=3)))
    assert b.steps[0].args == ["-i", "in.mp4", "-map", "0:v?", "-map", "0:a:1", "-map", "0:a:2", "-c", "copy",
                               "-disposition:a:0", "0", "-disposition:a:1", "default", "-movflags", "+faststart",
                               "out.mp4"]


def test_background_music_loops_and_mixes():
    b = build_main({"atools": ed("atools", music={"x": 1}, music_vol=30)}, ctx(assets={"music": "music.m4a"}))
    assert b.steps[0].args == [
        "-i", "in.mp4", "-stream_loop", "-1", "-i", "music.m4a", "-filter_complex",
        "[1:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,volume=0.3,atrim=0:120.000[a1];"
        "[0:a:0][a1]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a2]",
        "-map", "0:v?", "-map", "[a2]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        "-t", "120", "out.mp4"]


def test_merge_compatible_uses_concat_demuxer():
    c = ctx(assets={"merge": ["m1.mp4"]}, asset_info={"merge": [info(dur=30)]})
    steps, new_src = build_pre({"merge": ed("merge", items=[{"x": 1}])}, c)
    assert new_src == "merged.mp4"
    assert steps[0].args == ["-f", "concat", "-safe", "0", "-i", "merge_list.txt", "-map", "0:v?", "-map", "0:a?",
                             "-c", "copy", "merged.mp4"]


def test_merge_different_videos_normalises_in_graph():
    c = ctx(assets={"merge": ["m1.mp4"]}, asset_info={"merge": [info(w=1280, h=720, dur=30, fps="30/1")]})
    steps, _ = build_pre({"merge": ed("merge", items=[{"x": 1}])}, c)
    assert steps == []
    b = build_main({"merge": ed("merge", items=[{"x": 1}])}, c)
    norm = ("scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,"
            "fps=25,format=yuv420p")
    audio = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
    assert b.steps[0].args[:6] == ["-i", "in.mp4", "-i", "m1.mp4", "-filter_complex",
                                   f"[0:v:0]{norm}[v1];[0:a:0]{audio}[a2];[1:v:0]{norm}[v3];[1:a:0]{audio}[a4];"
                                   "[v1][a2][v3][a4]concat=n=2:v=1:a=1[v5][a6]"]
    assert b.duration == 150


def test_output_only_tools_skip_the_main_pass():
    assert build_main({"audio": ed("audio"), "gif": ed("gif"), "ss": ed("ss")}, ctx()) is None
    assert main_edits({"audio": {}, "split": {}, "trim": {}}) == {"trim": {}}


def test_check_edits_reports_missing_values_and_reverse_limit():
    with pytest.raises(EditError, match="trim range"):
        check_edits({"trim": ed("trim")}, 100, 60)
    with pytest.raises(EditError, match="limited to 60s"):
        check_edits({"reverse": {}}, 100, 60)
    check_edits({"reverse": {}, "trim": ed("trim", ranges=[[0, 30]])}, 100, 60)
    with pytest.raises(EditError, match="turned off"):
        check_edits({"reverse": {}}, 10, 0)


# ---------------------------------------------------------------------------- individual tools
def test_trim_helpers():
    assert trim.kept_ranges(ed("trim", mode="remove", ranges=[[10, 20]]), 60) == [(0.0, 10.0), (20.0, 60.0)]
    g = Graph()
    g.v, g.a = "0:v:0", ["0:a:0"]
    trim.join_ranges(g, [(0, 2), (3, 6)])
    assert g.filtergraph == (
        "[0:v:0]split=2[v1][v2];[0:a:0]asplit=2[a3][a4];"
        "[v1]trim=start=0:end=2,setpts=PTS-STARTPTS[v5];[a3]atrim=start=0:end=2,asetpts=PTS-STARTPTS[a6];"
        "[v2]trim=start=3:end=6,setpts=PTS-STARTPTS[v7];[a4]atrim=start=3:end=6,asetpts=PTS-STARTPTS[a8];"
        "[v5][a6][v7][a8]concat=n=2:v=1:a=1[v9][a10]")
    assert g.duration == 5


def test_split_args():
    assert split.segment_args("out.mp4", "part%02d.mp4", "time", 600, 1800, "mp4") == [
        "-i", "out.mp4", "-map", "0:v?", "-map", "0:a?", "-c", "copy", "-f", "segment", "-segment_time", "600",
        "-reset_timestamps", "1", "-segment_start_number", "1", "-segment_format_options", "movflags=+faststart",
        "part%02d.mp4"]
    assert "-segment_times" in split.segment_args("a.mkv", "p%02d.mkv", "at", [300, 750], 1800, "mkv")
    assert split.segment_args("a.mkv", "p%02d.mkv", "parts", 4, 1800, "mkv")[11] == "450"
    assert split.size_part_args("a.mp4", 12.5, 500_000_000, "part01.mp4") == [
        "-ss", "12.5", "-i", "a.mp4", "-map", "0:v?", "-map", "0:a?", "-c", "copy", "-fs", "500000000",
        "-avoid_negative_ts", "make_zero", "part01.mp4"]
    assert split.part_name("My Clip", 3, "mp4") == "My Clip - Part 03.mp4"
    assert split.pattern("100% Real", "mp4") == "100%% Real - Part %02d.mp4"


def test_merge_helpers():
    assert merge.compatible([info(), info(dur=10)])
    assert not merge.compatible([info(), info(w=1280, h=720)])
    assert not merge.compatible([info(), info(acodec="mp3")])
    assert merge.concat_list(["in.mp4", "it's.mp4"]) == "file 'in.mp4'\nfile 'it'\\''s.mp4'\n"


def test_extract_audio_args():
    p = ed("audio", fmt="mp3", br=320, range=[30, 90])
    assert extract_audio.args("out.mp4", "a.mp3", p, info(), "Clip", "Artist", "cover.jpg") == [
        "-ss", "30", "-t", "60", "-i", "out.mp4", "-i", "cover.jpg", "-map", "0:a:0", "-map", "1:v:0", "-c:v", "mjpeg",
        "-disposition:v:0", "attached_pic", "-metadata:s:v", "title=Cover", "-metadata:s:v", "comment=Cover (front)",
        "-c:a", "libmp3lame", "-b:a", "320k", "-map_metadata", "-1", "-metadata", "title=Clip", "-metadata",
        "artist=Artist", "-id3v2_version", "3", "a.mp3"]
    copy = ed("audio", fmt="copy")
    assert extract_audio.output_ext(copy, info()) == "m4a"
    assert extract_audio.args("x.mkv", "a.m4a", copy, info(), "T", None, None) == [
        "-i", "x.mkv", "-map", "0:a:0", "-vn", "-c:a", "copy", "-map_metadata", "-1", "-metadata", "title=T", "a.m4a"]
    assert extract_audio.args("x", "a.opus", ed("audio", fmt="opus"), info(), "T", None, "c.jpg")[:6] == [
        "-i", "x", "-map", "0:a:0", "-vn", "-c:a"]


def test_watermark_positions_and_motion():
    assert watermark.position("tl", 10) == ("10", "10")
    assert watermark.position("b", 30) == ("(W-w)/2", "H-h-30")
    assert watermark.position("xy", 0, [40, 60]) == ("40", "60")
    assert watermark.motion_xy("move", "br", 24, None, 5) == ("abs(mod(t*120,2*(W-w))-(W-w))",
                                                              "abs(mod(t*84,2*(H-h))-(H-h))")
    assert watermark.motion_xy("scroll", "b", 20, None, 5) == ("W-mod(t*120,W+w)", "H-h-20")
    assert watermark.motion_xy("random", "br", 24, None, 4)[0] == "(W-w)*abs(sin(floor(t/4)*12.9898+1.7))"
    g = Graph()
    g.v, g.w, g.h = "0:v:0", 1920, 1080
    watermark.overlay_logo(g, 1, ed("wmlogo", file={"x": 1}, window=[5, 10]))
    assert g.filtergraph == ("[1:v]scale=288:-1,format=rgba,colorchannelmixer=aa=0.9[v1];"
                             "[0:v:0][v1]overlay=x='W-w-24':y='24':enable='between(t,5,10)'[v2]")
    assert watermark.text_px({"size": 6}, 1080) == 65


def test_compress_and_convert_helpers():
    assert compress.target_kbps(50 * 1024 * 1024, 120, 192) == 3198
    assert compress.target_kbps(50 * 1024 * 1024, 120) == 3262  # default 128k audio
    assert compress.video_args("h265", 24, None, "mp4") == ["-c:v", "libx265", "-preset", "veryfast", "-crf", "24",
                                                             "-pix_fmt", "yuv420p", "-tag:v", "hvc1"]
    assert compress.video_args("h264", 20, "h264_qsv", "mkv")[:6] == ["-c:v", "h264_qsv", "-preset", "veryfast",
                                                                     "-global_quality", "20"]
    assert compress.pass_args("h265", 1, "pl") == ["-x265-params", "pass=1:stats=pl.log"]
    assert convert.remux_ok(info(), "mp4") and convert.remux_ok(info(), "mkv")
    assert not convert.remux_ok(info(), "webm") and not convert.remux_ok(info(acodec="dts"), "mp4")
    assert convert.video_fits(info(acodec="dts"), "mp4")


def test_resolution_crop_rotate_speed_fade_meta():
    assert resolution.scale(1920, 1080, 720, False) == ("scale=-2:720:flags=lanczos", 1280, 720)
    assert resolution.scale(1080, 1920, 720, False) == ("scale=720:-2:flags=lanczos", 720, 1280)
    assert resolution.scale(1280, 720, 1080, False)[0] is None
    assert resolution.scale(1280, 720, 1080, True)[0] == "scale=-2:1080:flags=lanczos"
    assert crop.canvas(1920, 1080, "1:1") == (1920, 1920)
    assert crop.crop_centre(1920, 1080, "4:5")[1:] == (864, 1080)
    assert rotate.filters(270, True, False) == ["transpose=2", "hflip"]
    assert rotate.metadata_input_args(180, False, True) == ["-display_rotation:v:0", "180", "-display_vflip:v:0"]
    assert speed.video_filter(0.25) == "setpts=PTS/0.25" and speed.audio_filters(0.25) == ["atempo=0.5", "atempo=0.5"]
    assert fade.video_filters(ed("fade", vin=2, vout=3), 60) == ["fade=t=in:st=0:d=2", "fade=t=out:st=57:d=3"]
    assert fade.audio_filters(ed("fade", audio=False), 60) == []
    assert metadata.args("Clip")[-2:] == ["-metadata", "title=Clip"]
    assert audio_tools.filters(ed("atools", voice=True))[0] == "highpass=f=80"
    assert audio_tools.kept_tracks(ed("atools", mute=True), 2) == []


def test_subtitles_gif_screenshots():
    assert subtitles.force_style(ed("subs", color="#FFD400", pos="top"), None, False).startswith(
        "FontSize=24,PrimaryColour=&H0000D4FF")
    assert subtitles.force_style(ed("subs"), "Iskoola Pota", True) == "FontName=Iskoola Pota"
    with pytest.raises(ValueError, match="no subtitle"):
        subtitles.extract_args("a", 0, info(), "o.srt")
    assert subtitles.extract_args("a", 0, info(subs=1), "o.srt") == ["-i", "a", "-map", "0:s:0", "-c:s", "srt",
                                                                     "o.srt"]
    assert gif.gif_args("o.mp4", "a.gif", ed("gif", range=[10, 13], fps=15, width=320), 60) == [
        "-ss", "10", "-t", "3", "-i", "o.mp4", "-filter_complex",
        "fps=15,scale=320:-2:flags=lanczos,split[s0][s1];[s0]palettegen=stats_mode=diff[p];"
        "[s1][p]paletteuse=dither=bayer:bayer_scale=5", "-loop", "0", "-an", "a.gif"]
    sticker = gif.sticker_args("o.mp4", "s.webm", ed("gif", sticker=True), 600)
    assert sticker[:4] == ["-ss", "0", "-t", "3"] and "libvpx-vp9" in sticker and "-an" in sticker
    assert screenshots.timestamps(ed("ss", count=4), 100) == [12.5, 37.5, 62.5, 87.5]
    assert screenshots.timestamps(ed("ss", mode="every", every=30), 100) == [30, 60, 90]
    assert screenshots.timestamps(ed("ss", mode="at", at=[5, 500]), 100) == [5]
