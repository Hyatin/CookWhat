"""Guard the common comparison dataset and run one of two GPU training adapters."""
import argparse
import json
from pathlib import Path
import random


def run(args):
    record = json.loads((args.data / "training-gate.json").read_text())
    if not record.get("hard_pass") or not record.get("explicit_training_approval"):
        raise SystemExit("Training gate blocked: licensed and reviewed train/dev data with split isolation and approval required.")
    classes = json.loads((args.data / "classes.json").read_text())
    args.output.mkdir(parents=True, exist_ok=True)
    random.seed(130)
    if args.model == "rf-detr-nano":
        import torch
        from rfdetr import RFDETRNano

        if not torch.cuda.is_available():
            raise SystemExit("CUDA is required for this trainer.")
        model = RFDETRNano()
        model.train(dataset_dir=str(args.data / "coco"), output_dir=str(args.output),
                    epochs=args.epochs, batch_size=args.batch, grad_accum_steps=1, seed=130)
        model.export(output_dir=str(args.output))
    else:
        import tensorflow as tf
        from tflite_model_maker import model_spec, object_detector

        if not tf.config.list_physical_devices("GPU"):
            raise SystemExit("CUDA is required for this trainer.")
        tf.keras.utils.set_random_seed(130)
        train = object_detector.DataLoader.from_pascal_voc(
            str(args.data / "voc/train/images"), str(args.data / "voc/train/xml"), classes)
        validation = object_detector.DataLoader.from_pascal_voc(
            str(args.data / "voc/valid/images"), str(args.data / "voc/valid/xml"), classes)
        model = object_detector.create(
            train, model_spec=model_spec.get("efficientdet_lite0"), validation_data=validation,
            epochs=args.epochs, batch_size=args.batch, train_whole_model=True,
        )
        model.export(export_dir=str(args.output), tflite_filename="efficientdet-lite0-int8.tflite")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=("rf-detr-nano", "efficientdet-lite0"))
    parser.add_argument("data", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--batch", type=int, default=2)
    run(parser.parse_args())
