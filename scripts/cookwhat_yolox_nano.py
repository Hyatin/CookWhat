#!/usr/bin/env python3
# -*- coding:utf-8 -*-
# CookWhat YOLOX-Nano Experiment for Fixed-Vocabulary Ingredient Detection
# 8 classes: bell_pepper, broccoli, carrot, chicken, egg, mushroom, potato, tomato

import os
import torch.nn as nn

from yolox.exp import Exp as MyExp


class Exp(MyExp):
    def __init__(self):
        super().__init__()

        # Model config (Nano architecture)
        self.depth = 0.33
        self.width = 0.25
        self.num_classes = 8
        self.exp_name = os.path.split(os.path.realpath(__file__))[1].split(".")[0]

        # Input size
        self.input_size = (416, 416)
        self.random_size = (10, 20)
        self.test_size = (416, 416)

        # Augmentation
        self.mosaic_prob = 0.5
        self.mosaic_scale = (0.5, 1.5)
        self.enable_mixup = False

        # Training
        self.max_epoch = 300
        self.warmup_epochs = 5
        self.no_aug_epochs = 15

        # Data paths (relative to YOLOX working directory)
        self.data_dir = "datasets/cookwhat"
        self.train_ann = "annotations/instances_train.json"
        self.val_ann = "annotations/instances_dev.json"

        # Class names
        self.class_names = [
            "bell_pepper",
            "broccoli",
            "carrot",
            "chicken",
            "egg",
            "mushroom",
            "potato",
            "tomato",
        ]

    def get_model(self, sublinear=False):
        from yolox.models import YOLOPAFPN, YOLOXHead, YOLOX

        def init_yolo(M):
            for m in M.modules():
                if isinstance(m, nn.BatchNorm2d):
                    m.eps = 1e-3
                    m.momentum = 0.03

        in_channels = [256, 512, 1024]
        backbone = YOLOPAFPN(
            self.depth, self.width,
            in_channels=in_channels,
            depthwise=True,
        )
        head = YOLOXHead(
            self.num_classes, self.width,
            in_channels=in_channels,
            depthwise=True,
        )
        self.model = YOLOX(backbone, head)
        self.model.apply(init_yolo)
        self.model.head.initialize_biases(1e-2)
        return self.model

    def get_dataset(self, cache=False, cache_type="ram"):
        from yolox.data import COCODataset, TrainTransform
        return COCODataset(
            data_dir=self.data_dir,
            json_file=self.train_ann,
            img_size=self.input_size,
            preproc=TrainTransform(
                max_labels=50,
                flip_prob=self.flip_prob,
                hsv_prob=self.hsv_prob,
            ),
            cache=cache,
            cache_type=cache_type,
        )

    def get_data_loader(self, batch_size, is_distributed, no_aug=False, cache_img=None):
        from yolox.data import (
            COCODataset, TrainTransform, MosaicDetection,
            YoloBatchSampler, DataLoader, InfiniteSampler,
            worker_init_reset_seed,
        )

        dataset = self.get_dataset(cache=cache_img, cache_type="ram" if cache_img else None)

        dataset = MosaicDetection(
            dataset,
            mosaic=not no_aug,
            img_size=self.input_size,
            preproc=TrainTransform(
                max_labels=120,
                flip_prob=self.flip_prob,
                hsv_prob=self.hsv_prob,
            ),
            degrees=self.degrees,
            translate=self.translate,
            mosaic_scale=self.mosaic_scale,
            shear=self.shear,
            perspective=self.perspective,
            enable_mixup=self.enable_mixup,
            mosaic_prob=self.mosaic_prob,
        )

        self.dataset = dataset

        if is_distributed:
            import torch.distributed as dist

            batch_size = batch_size // dist.get_world_size()

        sampler = InfiniteSampler(len(self.dataset), seed=self.seed if self.seed else 0)
        batch_sampler = YoloBatchSampler(
            sampler, batch_size, self.dataloader_pin_memory,
            mosaic=not no_aug,
        )

        dataloader = DataLoader(
            self.dataset,
            batch_sampler=batch_sampler,
            num_workers=self.data_num_workers,
            pin_memory=self.dataloader_pin_memory,
            worker_init_fn=worker_init_reset_seed,
        )

        return dataloader

    def get_eval_dataset(self, **kwargs):
        from yolox.data import COCODataset, ValTransform
        legacy = kwargs.get("legacy", False)
        return COCODataset(
            data_dir=self.data_dir,
            json_file=self.val_ann,
            img_size=self.test_size,
            preproc=ValTransform(legacy=legacy),
        )

    def get_eval_loader(self, batch_size, is_distributed, **kwargs):
        from yolox.data import COCODataset, ValTransform, DataLoader, SequentialSampler

        valdataset = self.get_eval_dataset(**kwargs)

        if is_distributed:
            from torch.utils.data.distributed import DistributedSampler

            sampler = DistributedSampler(valdataset, shuffle=False)
        else:
            sampler = SequentialSampler(valdataset)

        dataloader = DataLoader(
            valdataset,
            sampler=sampler,
            batch_size=batch_size,
            num_workers=self.data_num_workers,
            pin_memory=self.dataloader_pin_memory,
        )

        return dataloader

    def get_evaluator(self, batch_size, is_distributed, testdev=False, legacy=False):
        from yolox.evaluators import COCOEvaluator
        return COCOEvaluator(
            dataloader=self.get_eval_loader(batch_size, is_distributed, legacy=legacy),
            img_size=self.test_size,
            confthre=self.test_conf,
            nmsthre=self.nmsthre,
            num_classes=self.num_classes,
        )
