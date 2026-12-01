"""Native Kokoro speakers, their audition scripts, and original voice-design presets."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KOKORO_GROUPS = {
    "a": ("American English", "en-us", "af_alloy af_aoede af_bella af_heart af_jessica af_kore af_nicole af_nova af_river af_sarah af_sky am_adam am_echo am_eric am_fenrir am_liam am_michael am_onyx am_puck am_santa"),
    "b": ("British English", "en-gb", "bf_alice bf_emma bf_isabella bf_lily bm_daniel bm_fable bm_george bm_lewis"),
    "e": ("Spanish", "es", "ef_dora em_alex em_santa"),
    "f": ("French", "fr-fr", "ff_siwis"),
    "h": ("Hindi", "hi", "hf_alpha hf_beta hm_omega hm_psi"),
    "i": ("Italian", "it", "if_sara im_nicola"),
    "j": ("Japanese", "ja", "jf_alpha jf_gongitsune jf_nezumi jf_tebukuro jm_kumo"),
    "p": ("Brazilian Portuguese", "pt-br", "pf_dora pm_alex pm_santa"),
    "z": ("Mandarin Chinese", "cmn", "zf_xiaobei zf_xiaoni zf_xiaoxiao zf_xiaoyi zm_yunjian zm_yunxi zm_yunxia zm_yunyang"),
}
ENGLISH_LINE = "Before we open the studio doors, take a moment to listen. Every recording begins with a little quiet and a familiar voice."
LINES = {
    "a": ENGLISH_LINE, "b": ENGLISH_LINE,
    "e": "Antes de abrir las puertas del estudio, escucha un momento. Cada grabación empieza con un poco de silencio y una voz familiar.",
    "f": "Avant d’ouvrir les portes du studio, prenons le temps d’écouter. Chaque enregistrement commence par un peu de silence et une voix familière.",
    "h": "स्टूडियो का दरवाज़ा खोलने से पहले एक पल सुनिए। हर रिकॉर्डिंग थोड़ी खामोशी और एक जानी पहचानी आवाज़ से शुरू होती है।",
    "i": "Prima di aprire le porte dello studio, ascolta un momento. Ogni registrazione comincia con un poco di silenzio e una voce familiare.",
    "j": "スタジオの扉を開ける前に、少し耳を澄ませてください。すべての録音は、静かな時間と、聞き慣れた声から始まります。",
    "p": "Antes de abrir as portas do estúdio, escute por um momento. Cada gravação começa com um pouco de silêncio e uma voz familiar.",
    "z": "在打开录音室的大门之前，请先安静地听一听。每一次录音，都从片刻的宁静和一个熟悉的声音开始。",
}
STARTERS = {
    "lantern": ("Lantern keeper", "Warm narration", "An older British woman with a low, warm voice. Read as a patient audiobook narrator with measured phrasing and a restrained smile.",
                "When the last train rolled away, she raised the lantern. Across the water, a second light was waiting for her."),
    "daybreak": ("Daybreak", "Broadcast", "A middle-aged American man anchoring the morning news. Firm baritone, crisp consonants, unhurried and clear, with natural pauses.",
                 "Good morning. The first boats are back in the harbor, and we have a live report from the market just across the bridge."),
    "hush": ("Hush", "Whisper", "A woman whispering very softly into a close microphone. Use a breathy, unvoiced whisper throughout, as though sharing a secret in a silent library.",
             "Keep the light low and listen for the footsteps. Behind the last blue door, someone has left a letter for you."),
    "nightwatch": ("Night watch", "Hushed speech", "An adult male doing close-mic ASMR. Whisper every single word, as silently as possible, with dry hissing breath, without using a pitched speaking voice. Calm and gentle, slow, very intimate.",
                   "Stay here for a moment. If we listen closely, we can hear the river moving through the trees beyond the campsite."),
    "fieldnotes": ("Field notes", "Documentary", "A mature man with a resonant, slightly weathered voice narrating a wildlife documentary. Calm curiosity, low pitch, and thoughtful pauses.",
                   "At the edge of the grassland, the herd comes to a stop. A small bird has already noticed what lies ahead."),
    "weekender": ("Weekender", "Conversation", "A young woman speaking in relaxed American English. Bright, conversational, friendly, with a natural smile and easy changes of pace.",
                  "I brought two coffees and a very old map. Pick a street we have never walked down, and let us see where it goes."),
    "daytrip": ("Day trip", "Conversation", "A friendly adult male host with an easy Australian accent. Speak naturally, with upbeat energy and a light, conversational rhythm.",
                "We have just enough time for one more stop. There is a little bakery around the corner that opens before the sun comes up."),
    "starlight": ("Starlight", "Storytelling", "A clear, expressive woman narrating a fairy tale. Playful and curious, with rounded vowels and a gentle sense of suspense.",
                  "Mira turned the little brass key, and every star in the painted ceiling began to move. She held her breath and looked up."),
    "courier": ("Courier", "Action dialogue", "A young adult woman reporting back to her crew over a radio. Quick, athletic, alert delivery with clean diction and clipped pauses.",
                "The last gate is open. Take the footbridge across the canal and meet me by the tower before the bell rings."),
    "archive": ("Archive room", "Whisper", "An older man whispering close to a microphone. Use very soft, airy, unvoiced syllables with short pauses, sharing a secret after hours.",
                "Move the blue folder just a little closer. There is a note hidden inside the cover, beside the faded photograph."),
    "atelier": ("Atelier", "Art narration", "A French woman who guides visitors around a small gallery. A poised, clear alto, lightly lyrical delivery, and patient pauses between thoughts.",
                "Entrez dans la lumière de cette petite salle. Sur le mur du fond, un dessin raconte toute une vie en quelques lignes."),
    "taller": ("El taller", "Conversation", "An adult man from Mexico talking to a friend in the workshop. A warm midrange voice, lively conversational pace, understated amusement.",
                "Pasa por el taller cuando termine la lluvia. Tengo una historia para ti y un café que todavía está caliente."),
    "harbor": ("Harbor master", "Character", "An elderly fisherman with a weathered low baritone and an Irish accent. Let the words roll with gentle humor like a tale told over supper.",
                "That boat has crossed the bay in every kind of weather. Pull up a chair and I will tell you how she got her name."),
    "guide": ("Signal guide", "Instruction", "An adult woman with an even, precise British speaking voice. Give patient instructions at a measured pace, emphasizing the key action in each sentence.",
              "Hold the switch until the green light appears. Release it slowly, then listen for two short tones before you begin."),
    "playcall": ("Play call", "Sports broadcast", "An energetic male sports commentator with a bright high baritone. Build excitement with quick phrasing and finish clearly on the final word.",
                 "They turn for home together. Watch the runner on the outside, finding one more stride as the crowd rises to its feet."),
    "softlight": ("Soft light", "Whisper", "A young adult woman speaking in a soft close-mic whisper. Breathy consonants and very little vocal tone. Slow, calm and reassuring.",
                  "Close your eyes for a moment and hear the rain on the window. The room is warm, and there is plenty of time."),
    "research": ("Observatory", "Science narration", "A clear German woman explaining a scientific observation. Warm, precise diction with a moderate pace and quiet curiosity.",
                 "Wenn die Sonne hinter dem Berg verschwindet, wird das erste Licht am Himmel sichtbar. Heute beobachten wir den Mond."),
    "notte": ("Radio notte", "Late-night radio", "An Italian man hosting a late-night radio show. A low resonant voice, conversational delivery and relaxed, slightly elongated vowels.",
              "La città si prepara a dormire, ma alla radio siamo ancora qui. Questa sera vi raccontiamo un viaggio lungo la costa."),
}
DESIGN_LANGUAGES = ("English", "Chinese", "French", "German", "Italian", "Japanese", "Korean", "Portuguese", "Russian", "Spanish")


CHATTER_LANGUAGES = "ar da de el en es fi fr he hi it ja ko ms nl no pl pt ru sv sw tr zh".split()

def design_references():
    for item in starter_voices():
        path = ROOT / "static/design-samples" / (item["id"] + ".wav")
        if path.is_file():
            yield {**item, "id": "designed-" + item["id"], "path": str(path)}


def kokoro_references():
    for item in design_references():
        yield {**item, "detail": item["detail"] + " · Kokoro + Chatterbox voice conversion"}


def native_voices():
    for language, _, voices in KOKORO_GROUPS.values():
        for voice in voices.split():
            yield {"id": voice, "name": voice.split("_")[1].title(), "language": language,
                   "gender": "Female" if voice[1] == "f" else "Male",
                   "detail": f"{language} · {'Female' if voice[1] == 'f' else 'Male'}",
                   "url": f"/previews/{voice}.wav"}


def references(engine):
    for voice in native_voices():
        key = voice["id"]
        path = ROOT / "static/previews" / (key + ".wav")
        if path.is_file():
            yield {**voice, "id": "library-" + key, "detail": voice["detail"] + " · Kokoro reference",
                   "path": str(path), "transcript": LINES[key[0]]}
    yield from design_references()


def starter_voices():
    for index, (key, (name, style, prompt, transcript)) in enumerate(STARTERS.items()):
        gender = "Female" if key in {"lantern", "hush", "weekender", "starlight", "courier", "atelier", "guide", "softlight", "research"} else "Male"
        language = {"atelier":"French", "taller":"Spanish", "research":"German", "notte":"Italian"}.get(key, "English")
        yield {"id": key, "name": name, "detail": f"{style} · {gender}", "gender": gender, "prompt": prompt, "language": language,
               "seed": 16 if key == "nightwatch" else 190 + index,
               "transcript": transcript, "url": f"/design-samples/{key}.wav"}
