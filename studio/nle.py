"""Edit-file export for other editors (Final Cut Pro, Premiere Pro, DaVinci Resolve).

The edit plan keeps source-time segments. These writers turn those segments into
timelines that point at the original video by file name only, so no local path of
this PC leaves the machine. The person places the original next to the files and
relinks if the editor asks. Overlays, cards and loudness repair stay in the
rendered MP4; these files carry the cuts only, and captions travel as SRT.
"""

from fractions import Fraction
from pathlib import PurePath
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr

# Common NTSC rates are stored as rounded floats by media.probe.
NTSC = {23.976: 24, 29.97: 30, 59.94: 60, 47.952: 48, 119.88: 120}


def frame_rate(fps):
    """Return (frame duration as Fraction seconds, nominal timebase, ntsc flag)."""
    fps = float(fps or 30.0)
    for value, base in NTSC.items():
        if abs(fps - value) < 0.02:
            return Fraction(1001, base * 1000), base, True
    base = max(1, round(fps))
    return Fraction(1, base), base, False


def media_name(name):
    """Keep only the file name; never a folder of this PC."""
    clean = PurePath(str(name).replace("\\", "/")).name.strip()
    return clean or "source.mp4"


def frames(seconds, frame):
    return int(round(Fraction(str(seconds)) / frame))


def frame_segments(plan, fps, source_duration):
    """Snap kept segments to whole frames, dropping anything shorter than one frame."""
    frame, _, _ = frame_rate(fps)
    limit = frames(source_duration, frame)
    out = []
    for seg in plan.get("segments", []):
        start = max(0, frames(seg["start"], frame))
        end = min(limit, frames(seg["end"], frame))
        if end - start >= 1:
            if out and start <= out[-1][1]:
                out[-1] = (out[-1][0], max(out[-1][1], end))
            else:
                out.append((start, end))
    if not out:
        raise ValueError("남길 구간이 없어 편집 파일을 만들 수 없습니다.")
    return out


def rational(count, frame):
    value = frame * count
    if value == 0:
        return "0s"
    if value.denominator == 1:
        return f"{value.numerator}s"
    return f"{value.numerator}/{value.denominator}s"


def timecode(count, base):
    seconds, ff = divmod(count, base)
    minutes, ss = divmod(seconds, 60)
    hh, mm = divmod(minutes, 60)
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def fcpxml(plan, info, source_name, title):
    """Final Cut Pro project (FCPXML 1.10, Final Cut Pro 10.6 or later)."""
    frame, _, _ = frame_rate(info.get("fps"))
    segs = frame_segments(plan, info.get("fps"), info["duration"])
    name = media_name(source_name)
    total = frames(info["duration"], frame)
    channels = max(1, int(info.get("audio_channels") or 2))
    layout = "mono" if channels == 1 else "stereo"
    clips, offset = [], 0
    for index, (start, end) in enumerate(segs, 1):
        length = end - start
        clips.append(
            f'        <asset-clip ref="r2" name={quoteattr(f"{name} {index}")} offset="{rational(offset, frame)}"'
            f' start="{rational(start, frame)}" duration="{rational(length, frame)}" format="r1" tcFormat="NDF"/>'
        )
        offset += length
    return "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-8"?>',
            "<!DOCTYPE fcpxml>",
            '<fcpxml version="1.10">',
            "  <resources>",
            f'    <format id="r1" frameDuration="{rational(1, frame)}" width="{int(info["width"])}"'
            f' height="{int(info["height"])}"/>',
            f'    <asset id="r2" name={quoteattr(name)} start="0s" duration="{rational(total, frame)}"'
            f' hasVideo="1" format="r1" hasAudio="1" audioSources="1" audioChannels="{min(channels, 2)}">',
            f'      <media-rep kind="original-media" src={quoteattr(quote(name))}/>',
            "    </asset>",
            "  </resources>",
            "  <library>",
            '    <event name="공공영상 제작소">',
            f"      <project name={quoteattr(title or '공공영상 편집')}>",
            f'        <sequence format="r1" duration="{rational(offset, frame)}" tcStart="0s" tcFormat="NDF"'
            f' audioLayout="{layout}" audioRate="48k">',
            "          <spine>",
            *["  " * 2 + clip for clip in clips],
            "          </spine>",
            "        </sequence>",
            "      </project>",
            "    </event>",
            "  </library>",
            "</fcpxml>",
            "",
        ]
    )


def xmeml(plan, info, source_name, title):
    """Premiere Pro and DaVinci Resolve sequence (Final Cut Pro 7 XML, xmeml 4)."""
    frame, base, ntsc = frame_rate(info.get("fps"))
    segs = frame_segments(plan, info.get("fps"), info["duration"])
    name = media_name(source_name)
    total = frames(info["duration"], frame)
    channels = 1 if int(info.get("audio_channels") or 2) == 1 else 2
    rate = f"<rate><timebase>{base}</timebase><ntsc>{'TRUE' if ntsc else 'FALSE'}</ntsc></rate>"
    file_full = (
        f'<file id="file-1"><name>{escape(name)}</name><pathurl>{escape(quote(name))}</pathurl>{rate}'
        f"<duration>{total}</duration><media><video><samplecharacteristics>{rate}"
        f"<width>{int(info['width'])}</width><height>{int(info['height'])}</height></samplecharacteristics></video>"
        f"<audio><channelcount>{channels}</channelcount></audio></media></file>"
    )
    video, audio, cursor = [], [[] for _ in range(channels)], 0
    for index, (start, end) in enumerate(segs, 1):
        length = end - start
        common = (
            f"<name>{escape(name)}</name><duration>{total}</duration>{rate}"
            f"<start>{cursor}</start><end>{cursor + length}</end><in>{start}</in><out>{end}</out>"
        )
        links = "".join(
            f"<link><linkclipref>{kind}-{index}</linkclipref></link>"
            for kind in ["v"] + [f"a{c + 1}" for c in range(channels)]
        )
        file_ref = file_full if index == 1 else '<file id="file-1"/>'
        video.append(f'<clipitem id="v-{index}">{common}{file_ref}{links}</clipitem>')
        for c in range(channels):
            audio[c].append(
                f'<clipitem id="a{c + 1}-{index}">{common}<file id="file-1"/>'
                f"<sourcetrack><mediatype>audio</mediatype><trackindex>{c + 1}</trackindex></sourcetrack>"
                f"{links}</clipitem>"
            )
        cursor += length
    audio_tracks = "".join(f"<track>{''.join(items)}</track>" for items in audio)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4">'
        f'<sequence id="sequence-1"><name>{escape(title or "공공영상 편집")}</name><duration>{cursor}</duration>{rate}'
        "<timecode><string>00:00:00:00</string><frame>0</frame><displayformat>NDF</displayformat></timecode>"
        f"<media><video><format><samplecharacteristics>{rate}<width>{int(info['width'])}</width>"
        f"<height>{int(info['height'])}</height></samplecharacteristics></format><track>{''.join(video)}</track></video>"
        f"<audio>{audio_tracks}</audio></media></sequence></xmeml>\n"
    )


def edl(plan, info, source_name, title):
    """CMX 3600 EDL, the simplest cut list most editors can read."""
    frame, base, _ = frame_rate(info.get("fps"))
    segs = frame_segments(plan, info.get("fps"), info["duration"])
    name = media_name(source_name)
    # EDL titles are plain ASCII-safe lines in many editors; keep the Korean title in a comment.
    lines = ["TITLE: PUBLIC VIDEO EDIT", "FCM: NON-DROP FRAME", f"* PROJECT: {title or '공공영상 편집'}", ""]
    cursor = 0
    for index, (start, end) in enumerate(segs, 1):
        length = end - start
        lines.append(
            f"{index:03d}  AX       AA/V  C        {timecode(start, base)} {timecode(end, base)} "
            f"{timecode(cursor, base)} {timecode(cursor + length, base)}"
        )
        lines.append(f"* FROM CLIP NAME: {name}")
        lines.append("")
        cursor += length
    return "\n".join(lines)


GUIDE = """편집 파일 안내 (공공영상 제작소)

이 폴더에는 자동 편집에서 남긴 구간만 담은 편집 파일이 들어 있어요.
영상 파일 자체는 들어 있지 않고, 원본 영상 파일 이름({name})만 적혀 있어요.

1. 원본 영상 {name}을 이 폴더에 함께 넣어 주세요.
2. 쓰는 프로그램에 맞는 파일을 여세요.
   - Final Cut Pro 10.6 이상: project.fcpxml (파일 > 가져오기 > XML)
   - Premiere Pro, DaVinci Resolve: premiere-resolve.xml
   - 그 밖의 편집기: cuts.edl
3. 영상이 없다고 나오면 '파일 다시 연결'로 원본 영상을 고르세요.
4. 자막은 ../landscape.srt를 따로 가져오세요.
   (Final Cut Pro: 파일 > 가져오기 > 자막)

편집 파일에는 자른 구간만 들어 있어요. 사진·안내 카드, 음량 보정,
'강동엽' 표시는 들어 있지 않으니 완성본은 함께 받은 MP4를 기준으로 확인하세요.
게시 전 사실·권한 확인 책임은 담당자에게 있어요.
"""


def files(plan, info, source_name, title):
    """Everything placed under 편집파일/ in an export bundle."""
    name = media_name(source_name)
    return {
        "project.fcpxml": fcpxml(plan, info, name, title),
        "premiere-resolve.xml": xmeml(plan, info, name, title),
        "cuts.edl": edl(plan, info, name, title),
        "README.txt": GUIDE.format(name=name),
    }
