"""Generate traceable ACE-Step multi-mask examples from a saved stereo reference."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1] / 'demo' / 'audio'
REGIONS = [[1.5, 2.1], [3.5, 4.2], [6.0, 6.6], [8.5, 9.2], [11.5, 12.3]]
CASES = [('balanced', 0.0, 101), ('balanced', 0.5, 101),
         ('balanced', 0.8, 101), ('aggressive', 1.0, 101), ('aggressive', 1.0, 102),
         ('balanced', 0.0, 102), ('balanced', 0.5, 102), ('balanced', 0.8, 102)]


def digest(path):
    """Hash file bytes to bind experimental records to their actual inputs."""
    h = hashlib.sha256()
    with Path(path).open('rb') as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def prepare_source(source_path, output_dir, start_seconds):
    """Save and verify a 16-second original excerpt at native 48 kHz stereo."""
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / 'original.wav'
    with sf.SoundFile(source_path) as source:
        if source.samplerate != 48000 or source.channels != 2:
            raise ValueError('Expected a stereo 48 kHz source')
        source.seek(round(start_seconds * source.samplerate))
        signal = source.read(16 * source.samplerate, dtype='float32', always_2d=True)
    if len(signal) != 16 * 48000:
        raise ValueError('Reference excerpt is incomplete')
    if output.exists():
        actual, rate = sf.read(output, dtype='float32', always_2d=True)
        if rate != 48000 or not np.array_equal(actual, signal):
            raise ValueError('Existing original.wav does not match the expected excerpt')
    else:
        sf.write(output, signal, 48000, subtype='FLOAT')
    return output


def main():
    """Run selected GPU inference cases, persisting complete experiment metadata."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--device', default='cuda')
    parser.add_argument('--ace-step-root', type=Path, required=True)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--metadata', type=Path, required=True)
    parser.add_argument('--source-start', type=float, default=45)
    parser.add_argument('--output', type=Path, default=ROOT)
    parser.add_argument('--steps', type=int, default=8)
    parser.add_argument('--case', action='append', type=int, choices=range(len(CASES)))
    args = parser.parse_args()
    selected = args.case if args.case is not None else list(range(len(CASES)))
    for case_index in selected:
        folder = args.output / f"case_{case_index:02d}"
        if folder.exists() and any(folder.iterdir()):
            raise FileExistsError(f"Refusing to overwrite existing demo output: {folder}")
    source = prepare_source(args.source, args.output, args.source_start)
    repo = args.ace_step_root.expanduser().resolve(strict=True)
    sys.path.insert(0, str(repo))
    from acestep.handler import AceStepHandler
    from acestep.inference import GenerationConfig, GenerationParams, generate_music
    from acestep.llm_inference import LLMHandler
    import torch

    model_dir = repo / 'checkpoints' / 'acestep-v15-turbo'
    files = [p for p in model_dir.glob('*') if p.is_file()]
    model_hashes = {p.name: digest(p) for p in files}
    revision = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=repo, text=True,
                              check=True, capture_output=True).stdout.strip()
    source_hash = digest(source)
    base = json.loads(args.metadata.read_text(encoding='utf-8'))
    handler = AceStepHandler()
    started = time.perf_counter()
    message, ready = handler.initialize_service(
        project_root=str(repo), config_path='acestep-v15-turbo', device=args.device,
        use_flash_attention=False, compile_model=False,
        offload_to_cpu=False, offload_dit_to_cpu=False, quantization=None,
        use_mlx_dit=False)
    init_seconds = time.perf_counter() - started
    if not ready:
        raise RuntimeError(f'Model initialization failed: {message}')
    llm = LLMHandler()
    for case_index in selected:
        mode, strength, seed = CASES[case_index]
        folder = args.output / f'case_{case_index:02d}'
        folder.mkdir(exist_ok=True)
        params = GenerationParams(task_type='repaint', src_audio=str(source),
            caption=base.get('caption', ''), lyrics=base.get('lyrics', ''),
            instrumental=bool(base.get('instrumental', False)),
            vocal_language=base.get('vocal_language', 'unknown'), bpm=base.get('bpm'),
            keyscale=base.get('keyscale', ''), timesignature=str(base.get('timesignature', '')),
            duration=16, repainting_start=REGIONS[0][0], repainting_end=REGIONS[-1][1],
            repainting_regions=REGIONS, chunk_mask_mode='explicit', repaint_mode=mode,
            repaint_strength=strength, enable_normalization=False, inference_steps=args.steps,
            guidance_scale=2.5, shift=1.0, seed=seed, thinking=False, dcw_enabled=False)
        config = GenerationConfig(batch_size=1, use_random_seed=False, seeds=[seed], audio_format='wav32')
        record = {'status': 'running', 'source_sha256': source_hash, 'source_path': str(source),
                  'source_origin': str(args.source), 'source_start_s': args.source_start, 'regions_s': REGIONS,
                  'params': asdict(params), 'config': asdict(config), 'repo_revision': revision,
                  'model_hashes': model_hashes, 'torch_version': torch.__version__,
                  'device': args.device, 'cuda_visible_devices': os.environ.get('CUDA_VISIBLE_DEVICES'),
                  'gpu_name': torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
                  'init_seconds': init_seconds}
        manifest = folder / 'manifest.json'
        manifest.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
        started = time.perf_counter()
        result = generate_music(handler, llm, params, config, save_dir=str(folder))
        record['generation_seconds'] = time.perf_counter() - started
        record['status'] = 'success' if result.success else 'failed'
        record['error'] = result.error
        if result.success and result.audios:
            output = Path(result.audios[0]['path'])
            if not output.is_file():
                raise RuntimeError('Generation succeeded but no audio file was saved')
            record['audio_path'] = str(output)
            record['audio_sha256'] = digest(output)
            record['sample_rate'] = result.audios[0]['sample_rate']
            record['audio_params'] = result.audios[0]['params']
        manifest.write_text(json.dumps(record, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
        print(f'case {case_index}: {record["status"]}, {record["generation_seconds"]:.1f} s', flush=True)
        if not result.success:
            raise RuntimeError(f'Generation failed: {result.error}')


if __name__ == '__main__':
    main()
