"""Build an owned, explicitly fictional Korean integration fixture; no real institution assets."""
from pathlib import Path
import json
import subprocess
import wave

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'private/fixtures'


def stamp(seconds):
    ms = round(seconds * 1000)
    return f'{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    font = 'C:/Windows/Fonts/malgun.ttf'
    image = Image.new('RGB', (1920, 1080), '#e6f2f5')
    draw = ImageDraw.Draw(image)
    for y in range(1080):
        t = y / 1080
        draw.line((0, y, 1920, y), fill=(int(220 + 15*t), int(238 + 4*t), int(244 - 6*t)))
    draw.ellipse((1300, -160, 2110, 650), fill='#d4e8ed')
    draw.rectangle((0, 700, 1920, 1080), fill='#d3e1cc')
    draw.polygon([(0, 1080), (650, 695), (1110, 695), (1920, 1080)], fill='#eeeae0')
    for x, top, width in [(120, 310, 260), (420, 390, 190), (1270, 360, 210), (1530, 300, 240)]:
        draw.rounded_rectangle((x, top, x + width, 720), radius=10, fill='#b8cdd7')
        for wx in range(x+25, x+width-15, 55):
            for wy in range(top+30, 680, 65):
                draw.rectangle((wx, wy, wx+22, wy+32), fill='#eef6f6')
    for x, y, radius in [(90, 520, 115), (530, 530, 95), (1470, 520, 115), (1820, 520, 150)]:
        draw.rounded_rectangle((x-13, y, x+13, 820), radius=5, fill='#8f7f68')
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill='#8eb49a')
        draw.ellipse((x-radius+35, y-radius-45, x+radius+5, y+radius-65), fill='#a5c3a5')
    # Two community participants, intentionally illustrated rather than real people.
    for x, y, scale, jacket in [(770, 575, 1.0, '#193e59'), (1120, 610, .85, '#b56f54')]:
        def p(a):
            return round(a * scale)
        draw.rounded_rectangle((x-p(62), y+p(100), x+p(62), y+p(300)), radius=p(36), fill=jacket)
        draw.rounded_rectangle((x-p(48), y+p(275), x-p(8), y+p(430)), radius=p(15), fill='#3f4e59')
        draw.rounded_rectangle((x+p(8), y+p(275), x+p(48), y+p(430)), radius=p(15), fill='#3f4e59')
        draw.ellipse((x-p(56), y-p(40), x+p(56), y+p(87)), fill='#e6bda0')
        draw.pieslice((x-p(61), y-p(52), x+p(61), y+p(56)), 180, 360, fill='#354951')
        draw.line((x+p(50), y+p(130), x+p(120), y+p(72)), fill=jacket, width=p(27))
        draw.ellipse((x+p(106), y+p(53), x+p(137), y+p(85)), fill='#e6bda0')
        draw.arc((x-p(17), y+p(25), x+p(17), y+p(58)), 10, 165, fill='#986c59', width=3)
    draw.text((105, 85), '함께 준비하는 시민 안전', font=ImageFont.truetype(font, 64), fill='#15364f')
    draw.text((109, 180), '이웃과 함께 배우는 안전한 일상', font=ImageFont.truetype(font, 30), fill='#557381')
    draw.rounded_rectangle((96, 959, 680, 1020), radius=16, fill='#f7faf6')
    draw.text((120, 971), '가상 안내 · 일러스트/합성 음성 시험 자료', font=ImageFont.truetype(font, 25), fill='#536a6e')
    image.save(OUT / 'scene.png')

    lines = json.loads((OUT / 'narration.json').read_text(encoding='utf-8-sig'))
    audio_chunks, subtitles, cursor = [], [], 0.0
    parameters = None
    for i, line in enumerate(lines):
        with wave.open(str(OUT / f'voice-{i}.wav'), 'rb') as voice:
            parameters = voice.getparams()
            raw = voice.readframes(voice.getnframes())
            duration = voice.getnframes() / voice.getframerate()
        gap = 1.3 if i else .4
        silence = b'\0' * (round(gap * parameters.framerate) * parameters.nchannels * parameters.sampwidth)
        audio_chunks += [silence, raw]
        start = cursor + gap
        end = start + duration
        subtitles.append(f'{i+1}\n{stamp(start)} --> {stamp(end)}\n{line}\n')
        cursor = end
    audio_chunks.append(b'\0' * (round(.6 * parameters.framerate) * parameters.nchannels * parameters.sampwidth))
    with wave.open(str(OUT / 'narration.wav'), 'wb') as audio:
        audio.setparams(parameters)
        audio.writeframes(b''.join(audio_chunks))
    (OUT / 'verified.srt').write_text('\n'.join(subtitles), encoding='utf-8')
    (OUT / 'official-evidence.txt').write_text(
        '가상 사업 시험자료 — 실제 기관·정책이 아닙니다.\n\n' + '\n'.join(lines) +
        '\n\n신청 기간: 2026년 12월 10일 ~ 2026년 12월 20일\n'
        '대상: 만 19세 이상 주민\n참가비: 무료\n'
        '신청 방법: 온라인 신청, 온라인 신청이 어려운 경우 방문 신청\n'
        '예외: 정원 마감 시 추가 접수 불가\n'
        '원본 일러스트는 자체 작성했고 합성 음성은 이 PC에서 생성했습니다. 외부 자료는 포함하지 않았습니다.\n', encoding='utf-8')
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    args = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'warning', '-loop', '1', '-framerate', '30',
            '-i', str(OUT/'scene.png'), '-i', str(OUT/'narration.wav'),
            '-c:v', 'libx264', '-preset', 'fast', '-crf', '16', '-pix_fmt', 'yuv420p',
            '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-shortest', '-movflags', '+faststart', str(OUT/'korean-guidance-1080p.mp4')]
    result = subprocess.run(args, capture_output=True, text=True)
    (OUT/'fixture-render.log').write_text(result.stderr, encoding='utf-8')
    if result.returncode:
        raise RuntimeError(result.stderr[-2000:])
    print(json.dumps({'video':str(OUT/'korean-guidance-1080p.mp4'), 'duration':round(cursor+.6, 2),
                      'fixture':'owned illustration + local Korean TTS, not a natural field recording'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
