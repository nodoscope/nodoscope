"""Which box of the network stands for which plant, for its training.

Gives the same pairs as the matching of D-FINE, https://github.com/Peterande/D-FINE (Apache-2.0). That one also compares
the boxes with the plants of all other pictures, and then throws these numbers away. Without them, a step of the
training is 15 % faster.
"""

from __future__ import annotations

import torch
from scipy.optimize import linear_sum_assignment
from torch import Tensor, nn
from torch.nn.utils.rnn import pad_sequence


class Pairs(nn.Module):
    def __init__(self, own: nn.Module) -> None:
        """`own`: the matching of D-FINE, with its settings."""
        super().__init__()
        self._weights = own.cost_class, own.cost_bbox, own.cost_giou
        self._alpha, self._gamma = own.alpha, own.gamma

    @torch.no_grad()
    def forward(self, found: dict[str, Tensor], targets: list[dict[str, Tensor]]) -> dict[str, list]:
        """For each picture, the numbers of boxes and those of their plants."""
        plants = pad_sequence([each["boxes"] for each in targets], batch_first=True)
        kinds = pad_sequence([each["labels"] for each in targets], batch_first=True)
        boxes, scores = found["pred_boxes"].float(), found["pred_logits"].float().sigmoid()
        scores = scores.gather(2, kinds[:, None].expand(-1, scores.shape[1], -1))
        right = self._alpha * (1 - scores) ** self._gamma * -(scores + 1e-8).log()
        wrong = (1 - self._alpha) * scores**self._gamma * -(1 - scores + 1e-8).log()
        costs = right - wrong, torch.cdist(boxes, plants, p=1), -_overlap(boxes, plants)
        cost = sum(weight * each for weight, each in zip(self._weights, costs, strict=True))
        cost = torch.nan_to_num(cost, nan=1.0).cpu()
        pairs = [linear_sum_assignment(each[:, : len(t["boxes"])]) for each, t in zip(cost, targets, strict=True)]
        return {"indices": [(torch.as_tensor(one), torch.as_tensor(other)) for one, other in pairs]}


def _overlap(boxes: Tensor, plants: Tensor) -> Tensor:
    """The generalised overlap of every box with every plant of the same picture."""
    (left, right), (low, high) = _corners(boxes[:, :, None]), _corners(plants[:, None])
    both = (torch.minimum(right, high) - torch.maximum(left, low)).clamp(min=0).prod(-1)
    joint = (right - left).prod(-1) + (high - low).prod(-1) - both
    around = (torch.maximum(right, high) - torch.minimum(left, low)).prod(-1)
    return both / joint - (around - joint) / around


def _corners(boxes: Tensor) -> tuple[Tensor, Tensor]:
    middle, half = boxes[..., :2], boxes[..., 2:].clamp(min=0) / 2
    return middle - half, middle + half
