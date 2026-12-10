"""Partial-label sigmoid classification objective for matched detector queries.

Matcher output contains canonical class indices for reviewed positives and -1
for unmatched queries. Unmatched regions share only explicitly verified
image-level negatives. Matching, localization loss and backbone remain the
student adapter's responsibility.
"""
import torch
from torch.nn.functional import binary_cross_entropy_with_logits


def partial_query_classification(
    logits, matched_classes, verified_absent, exhaustive=None, *, separate_normalization=True
):
    if logits.ndim != 3 or matched_classes.shape != logits.shape[:2]:
        raise ValueError("Expected batch × query × class scores and matched class indices")
    if verified_absent.shape != (logits.shape[0], logits.shape[2]) or verified_absent.dtype != torch.bool:
        raise ValueError("Expected verified image × class negative mask")
    if matched_classes.dtype != torch.long or ((matched_classes < -1) | (matched_classes >= logits.shape[2])).any():
        raise ValueError("Invalid matched classes")
    positive = torch.zeros_like(logits, dtype=torch.bool)
    image_ids, query_ids = torch.where(matched_classes >= 0)
    positive[image_ids,query_ids,matched_classes[image_ids,query_ids]] = True
    negatives = verified_absent[:,None,:].expand_as(positive)
    if exhaustive is not None:
        if exhaustive.shape != (logits.shape[0],) or exhaustive.dtype != torch.bool:
            raise ValueError("Expected a verified exhaustiveness flag per image")
        # Only exhaustive images supervise unmatched queries as no-object.
        negatives = negatives | (exhaustive[:,None,None] & ~positive)
    if (positive & negatives).any():
        raise ValueError("A positive conflicts with a verified absence")
    if separate_normalization:
        # Normalize within each image and each evidence group. Extra absent
        # classes must not change the contribution of a reviewed positive.
        def image_mean(values, mask):
            count = mask.sum(dim=(1, 2)).clamp_min(1)
            return (values.masked_fill(~mask, 0).sum(dim=(1, 2)) / count).mean()

        return (
            image_mean(torch.nn.functional.softplus(-logits.float()), positive)
            + image_mean(torch.nn.functional.softplus(logits.float()), negatives)
        )
    supervised = positive | negatives
    if not supervised.any():
        return logits.sum()*0
    return binary_cross_entropy_with_logits(logits[supervised],positive[supervised].to(logits.dtype))


def smoke():
    logits = torch.zeros((2,12,100),requires_grad=True)
    matches = torch.full((2,12),-1,dtype=torch.long)
    matches[0,1] = 8
    matches[1,3] = 99
    absent = torch.zeros((2,100),dtype=torch.bool)
    absent[1,12] = True
    loss = partial_query_classification(logits,matches,absent)
    loss.backward()
    first = logits.grad[0]
    second = logits.grad[1]
    assert int(torch.count_nonzero(first)) == 1 and first[1,8] < 0
    assert int(torch.count_nonzero(second)) == 13 and second[3,99] < 0
    assert (second[:,12] > 0).all()
    assert logits.grad[0,0].abs().sum()==0
    logits.grad = None
    complete = torch.tensor([True, False])
    partial_query_classification(logits, matches, absent, complete).backward()
    assert (logits.grad[0,0] > 0).all()
    assert logits.grad[1,0,10] == 0
    for absent_count in (0, 1, 6):
        trial = torch.zeros((1, 300, 144), requires_grad=True)
        assigned = torch.full((1, 300), -1, dtype=torch.long)
        assigned[0, 0] = 0
        excluded = torch.zeros((1, 144), dtype=torch.bool)
        excluded[0, 1:absent_count + 1] = True
        partial_query_classification(trial, assigned, excluded).backward()
        assert trial.grad[0, 0, 0].item() == -0.5
        assert torch.count_nonzero(trial.grad[0, 1:, 0]) == 0
        assert torch.count_nonzero(trial.grad[..., absent_count + 1:]) == 0
        assert torch.isclose(trial.grad.clamp_min(0).sum(), torch.tensor(.5 if absent_count else 0.))
    empty = torch.zeros((1, 2, 3), requires_grad=True)
    unmatched = torch.full((1, 2), -1, dtype=torch.long)
    explicit = torch.tensor([[False, True, False]])
    partial_query_classification(empty, unmatched, explicit).backward()
    assert torch.equal(empty.grad, torch.tensor([[[0., .25, 0.], [0., .25, 0.]]]))
    print("100-class gradient check passed for exhaustive background and partial unknown regions")


if __name__=="__main__":
    smoke()
