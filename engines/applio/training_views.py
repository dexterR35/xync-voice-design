"""Formant navigation and page structure for the training workspace."""
from contextlib import contextmanager
from html import escape

import gradio as gr

STAGES = (
    ("setup", "Model setup", "Name and audio format", "Set the model name, output sample rate, and vocoder."),
    ("recordings", "Recordings", "Dataset preparation", "Choose a folder of clean recordings. For multiple speakers, group clips in consecutive numbered subfolders starting at 0."),
    ("features", "Extract features", "Pitch and voice embeddings", "Extract the pitch and speaker features from your prepared recordings."),
    ("training", "Train model", "Epochs and checkpoints", "Set the training schedule, review the terms, and start your run."),
    ("exports", "Export files", "Weights and retrieval index", "Select trained files to download their checkpoints and retrieval indexes."),
    ("library", "Add to studio", "Voice library", "Publish an exported checkpoint to the studio voice library. Its matching index is included when available."),
)

ICONS = {
    "setup": "M3 7h8m4 0h6M3 17h12m4 0h2M11 4v6m4 4v6",
    "recordings": "M2 12h3l3-7 4 14 4-11 2 4h4",
    "features": "M4 17V7m4 13V4m4 12V8m4 13V3m4 14V7",
    "training": "M7 4v16l13-8z",
    "exports": "M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5",
    "library": "M4 4h3v16H4zM10 4h3v16h-3zM16 6l3-1 4 14-3 1z",
}


def icon(key):
    return (f'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="{ICONS[key]}"/></svg>')


def header(studio_url):
    return f"""<studio-header data-studio="{studio_url}"></studio-header>
    <studio-banner class="ft-banner"><h1>Voice training<span>.</span></h1><p>Train a voice from your recordings and bring it into Formant.</p></studio-banner>"""


def sidebar(gpu):
    stages = "".join(
        f'<a href="#{key}" data-stage="{key}"><i>{icon(key)}</i><span><strong>{name}</strong><small>{hint}</small></span></a>'
        for key, name, hint, _ in STAGES
    )
    return f"""<nav class="ft-rail" aria-label="Training workflow">
          <h2>Workflow</h2>{stages}
        </nav>
        <section class="ft-session"><h2>Session</h2>
          <dl><dt>Model</dt><dd data-summary="name">my-project</dd>
          <dt>Output</dt><dd data-summary="audio">40 kHz · HiFi-GAN</dd>
          <dt>Host device</dt><dd>{escape(gpu)}</dd></dl></section>"""


def markup(content, **kwargs):
    return gr.HTML(value=content, padding=False, container=False,
                   apply_default_css=False, **kwargs)


@contextmanager
def stage(number, *args, **kwargs):
    key, name, _, description = STAGES[int(number) - 1]
    with gr.Column(elem_classes="ft-stage", elem_id="work-" + key, min_width=0):
        markup(f'<header class="ft-stage-head"><i>{icon(key)}</i><div><h2 tabindex="-1">{name}</h2>'
               f'<p>{escape(description)}</p></div></header>')
        yield
        previous = STAGES[number - 2] if number > 1 else None
        following = STAGES[number] if number < len(STAGES) else None
        footer = f'<a class="ft-prev" href="#{previous[0]}">Back to {previous[1].lower()}</a>' if previous else ''
        if following:
            footer += f'<a class="ft-next" href="#{following[0]}">Continue to {following[1].lower()}</a>'
        markup(f'<nav class="ft-steps" aria-label="Adjacent steps">{footer}</nav>')

