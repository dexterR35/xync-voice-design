# Applio voice conversion and training

Select **Applio / RVC** in Formant. Upload your recording, select **RVC Base** or a trained voice, and convert it. A matching retrieval index beside the voice is picked up automatically. A saved take can also be sent straight from History to the conversion panel.

**Open Applio training** opens the host's training panel on loopback port 6969. Prepare your dataset, extract features and train a checkpoint. In **Add to studio**, choose an exported inference checkpoint and publish it to the voice library. Refresh trained voices in Formant. The studio coordinates training steps with the render queue. Training a custom voice requires a dataset and takes longer than converting a performance.

The Windows launcher sets up the pinned Applio source, its dedicated Python runtime and the default conversion assets on first use. You can also provision Applio from the project root before a session.

```powershell
.\.venv\Scripts\python.exe studio_setup.py applio
```

For standalone conversion, use the Applio environment and job runner in this directory. The job accepts absolute input and output paths, a model name in `models`, an optional local index name, device and pitch in semitones.

```json
{"input":"C:/Audio/performance.wav","output":"C:/Audio/take.wav","model":"RVC Base.pth","device":"cpu","pitch":0}
```

```powershell
.\.venv\Scripts\python.exe run.py job.json
```

The RVC Base entry uses speaker 0 of Applio's 40 kHz v2 HiFi-GAN generator. The library lets you audition and select all 108 distinct embeddings in that checkpoint plus ten individual VCTK checkpoints. Use `sid` in a standalone job to choose a model's speaker ID. The training panel publishes speaker IDs alongside exported multi-speaker models. For upstream code and model terms, see [Applio](https://github.com/IAHispano/Applio) and its [published resources](https://huggingface.co/IAHispano/Applio/tree/main/Resources).
