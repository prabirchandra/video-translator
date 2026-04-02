import os
import uuid
import re
from flask import Flask, request, jsonify, render_template, send_file
import yt_dlp
import whisper
from deep_translator import GoogleTranslator
from gtts import gTTS
from fpdf import FPDF
import tempfile
import subprocess
from datetime import datetime

# ADDED: static_folder so Flask serves your PWA files
app = Flask(__name__, static_folder='static')

# Create downloads folder
DOWNLOAD_FOLDER = 'downloads'
os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)

# Supported languages
LANGUAGES = {
    'en': 'English',
    'zh-CN': 'Chinese (Simplified)',
    'bn': 'Bengali',
    'pt': 'Portuguese',
    'es': 'Spanish',
    'fr': 'French',
    'de': 'German',
    'it': 'Italian',
    'ru': 'Russian',
    'ja': 'Japanese',
    'ko': 'Korean',
    'ar': 'Arabic',
    'nl': 'Dutch',
    'pl': 'Polish',
    'tr': 'Turkish',
    'vi': 'Vietnamese',
    'th': 'Thai',
    'hi': 'Hindi'
}

# Map for gTTS
GTTS_MAP = {
    'en': 'en', 'zh-CN': 'zh-cn', 'bn': 'bn', 'pt': 'pt', 'es': 'es',
    'fr': 'fr', 'de': 'de', 'it': 'it', 'ru': 'ru', 'ja': 'ja',
    'ko': 'ko', 'ar': 'ar', 'nl': 'nl', 'pl': 'pl', 'tr': 'tr',
    'vi': 'vi', 'th': 'th', 'hi': 'hi'
}

def split_text_for_translation(text, max_chars=4900):
    """Split text into chunks under max_chars, respecting sentence boundaries"""
    chunks = []
    sentences = re.split(r'(?<=[.!?])\s+', text)
    
    current_chunk = ""
    for sentence in sentences:
        if len(current_chunk) + len(sentence) + 1 <= max_chars:
            if current_chunk:
                current_chunk += " " + sentence
            else:
                current_chunk = sentence
        else:
            if current_chunk:
                chunks.append(current_chunk)
            current_chunk = sentence
    
    if current_chunk:
        chunks.append(current_chunk)
    
    return chunks

def translate_long_text(text, source_lang, target_lang):
    """Translate long text by splitting into chunks"""
    if source_lang == target_lang:
        return text
    
    chunks = split_text_for_translation(text)
    print(f"  Splitting into {len(chunks)} chunks for translation")
    
    translator = GoogleTranslator(source=source_lang, target=target_lang)
    translated_chunks = []
    
    for i, chunk in enumerate(chunks):
        print(f"  Translating chunk {i+1}/{len(chunks)} ({len(chunk)} chars)...")
        try:
            translated = translator.translate(chunk)
            translated_chunks.append(translated)
        except Exception as e:
            print(f"  Chunk {i+1} failed: {e}")
            translated_chunks.append(chunk)
    
    return ' '.join(translated_chunks)

def create_audio_with_ffmpeg(text, filename, lang):
    """Create audio from long text using ffmpeg to combine multiple TTS files"""
    tts_lang = GTTS_MAP.get(lang, 'en')
    max_tts_chars = 4000
    
    if len(text) <= max_tts_chars:
        tts = gTTS(text=text, lang=tts_lang, slow=False)
        tts.save(filename)
        return
    
    chunks = split_text_for_translation(text, max_tts_chars)
    print(f"  Splitting audio into {len(chunks)} chunks")
    
    temp_files = []
    for i, chunk in enumerate(chunks):
        temp_file = os.path.join(tempfile.gettempdir(), f'tts_chunk_{i}.mp3')
        try:
            tts = gTTS(text=chunk, lang=tts_lang, slow=False)
            tts.save(temp_file)
            temp_files.append(temp_file)
            print(f"  Created audio chunk {i+1}/{len(chunks)}")
        except Exception as e:
            print(f"  Chunk {i+1} failed: {e}")
    
    if not temp_files:
        raise Exception("No audio chunks were created")
    
    if len(temp_files) == 1:
        os.rename(temp_files[0], filename)
    else:
        list_file = os.path.join(tempfile.gettempdir(), 'concat_list.txt')
        with open(list_file, 'w') as f:
            for temp_file in temp_files:
                f.write(f"file '{temp_file}'\n")
        
        subprocess.run([
            'ffmpeg', '-f', 'concat', '-safe', '0', '-i', list_file,
            '-c', 'copy', filename
        ], capture_output=True, check=True)
        
        os.remove(list_file)
    
    for temp_file in temp_files:
        try:
            os.remove(temp_file)
        except:
            pass

def get_language_name(lang_code):
    """Get full language name from code"""
    return LANGUAGES.get(lang_code, lang_code)

@app.route('/')
def index():
    return render_template('index.html', languages=LANGUAGES)

@app.route('/translate', methods=['POST'])
def translate():
    try:
        request_id = str(uuid.uuid4())[:8]
        
        video_url = request.form.get('url')
        source_lang = request.form.get('source_lang', 'en')
        target_lang = request.form.get('target_lang', 'bn')
        
        if not video_url:
            return jsonify({'error': 'No URL provided'}), 400
        
        print(f"\n[{request_id}] ========== START ==========")
        print(f"[{request_id}] Processing: {video_url}")
        print(f"[{request_id}] Source: {source_lang}, Target: {target_lang}")
        
        # File paths
        audio_file = os.path.join(DOWNLOAD_FOLDER, f'{request_id}.mp3')
        txt_file = os.path.join(DOWNLOAD_FOLDER, f'{request_id}.txt')
        pdf_file = os.path.join(DOWNLOAD_FOLDER, f'{request_id}.pdf')
        mp3_file = os.path.join(DOWNLOAD_FOLDER, f'{request_id}_audio.mp3')
        
        # Step 1: Download audio
        print(f"[{request_id}] Downloading audio...")
        ydl_opts = {
            'format': 'bestaudio/best',
            'postprocessors': [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
            }],
            'outtmpl': os.path.splitext(audio_file)[0],
            'quiet': True,
        }
        
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([video_url])
        print(f"[{request_id}] Download complete")
        
        # Step 2: Transcribe
        print(f"[{request_id}] Transcribing...")
        model = whisper.load_model("base")
        result = model.transcribe(audio_file, language=source_lang)
        original_text = result["text"]
        
        if not original_text.strip():
            return jsonify({'error': 'No speech detected'}), 400
        
        print(f"[{request_id}] Transcription: {len(original_text)} characters")
        
        # Step 3: Translate
        print(f"[{request_id}] Translating {source_lang} -> {target_lang}...")
        translated_text = translate_long_text(original_text, source_lang, target_lang)
        print(f"[{request_id}] Translation complete: {len(translated_text)} characters")
        
        # Step 4: Format text with paragraphs
        sentences = re.split(r'(?<=[.!?])\s+', translated_text)
        paragraphs = []
        for i in range(0, len(sentences), 4):
            paragraph = ' '.join(sentences[i:i+4])
            if paragraph.strip():
                paragraphs.append(paragraph)
        
        # Create header/title
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        source_name = get_language_name(source_lang)
        target_name = get_language_name(target_lang)
        
        header = f"""VIDEO TRANSLATION REPORT
========================================
Date: {timestamp}
Source Language: {source_name}
Target Language: {target_name}
Video URL: {video_url}
========================================

TRANSLATED TRANSCRIPT:
========================================

"""
        
        formatted_text = header + '\n\n'.join(paragraphs)
        
        # Step 5: Save text file with header
        with open(txt_file, 'w', encoding='utf-8') as f:
            f.write(formatted_text)
        print(f"[{request_id}] Saved text file")
        
        # Step 6: Create PDF with header
        print(f"[{request_id}] Creating PDF...")
        pdf = FPDF()
        pdf.add_page()
        pdf.set_auto_page_break(auto=True, margin=15)
        
        # Try to use Unicode font
        try:
            pdf.add_font('DejaVu', '', 'DejaVuSansCondensed.ttf', uni=True)
            pdf.set_font('DejaVu', '', 11)
        except:
            pdf.set_font('helvetica', '', 11)
        
        # Add title/header to PDF
        pdf.set_font_size(16)
        pdf.set_font(style='B')
        pdf.cell(0, 10, 'Video Translation Report', 0, 1, 'C')
        pdf.ln(5)
        
        pdf.set_font_size(10)
        pdf.set_font(style='')
        pdf.cell(0, 6, f'Date: {timestamp}', 0, 1)
        pdf.cell(0, 6, f'Source Language: {source_name}', 0, 1)
        pdf.cell(0, 6, f'Target Language: {target_name}', 0, 1)
        pdf.cell(0, 6, f'Video URL: {video_url}', 0, 1)
        pdf.ln(8)
        
        pdf.set_font_size(12)
        pdf.set_font(style='B')
        pdf.cell(0, 8, 'Translated Transcript:', 0, 1)
        pdf.ln(4)
        
        pdf.set_font_size(11)
        pdf.set_font(style='')
        
        # Add paragraphs
        for paragraph in paragraphs:
            if paragraph.strip():
                clean_para = re.sub(r'[\u200b\u200c\u200d\u200e\u200f\ufeff]', '', paragraph)
                pdf.multi_cell(0, 6, clean_para)
                pdf.ln(4)
        
        pdf.output(pdf_file)
        print(f"[{request_id}] Saved PDF")
        
        # Step 7: Create audio
        audio_url = None
        if target_lang in GTTS_MAP:
            try:
                print(f"[{request_id}] Creating audio...")
                create_audio_with_ffmpeg(translated_text, mp3_file, target_lang)
                audio_url = f'/download/{request_id}_audio.mp3'
                print(f"[{request_id}] Audio created")
            except Exception as e:
                print(f"[{request_id}] Audio failed: {e}")
                audio_url = None
        
        print(f"[{request_id}] ========== COMPLETE ==========\n")
        
        return jsonify({
            'success': True,
            'text_file': f'/download/{request_id}.txt',
            'pdf_file': f'/download/{request_id}.pdf',
            'audio_file': audio_url
        })
        
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/download/<filename>')
def download(filename):
    filepath = os.path.join(DOWNLOAD_FOLDER, filename)
    if os.path.exists(filepath):
        return send_file(filepath, as_attachment=True)
    return jsonify({'error': 'File not found'}), 404

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)