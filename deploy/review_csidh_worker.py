"""Compatibility entry point for existing CSIDH review commands."""
if __package__:
    from . import review_research_worker as review
else:
    import review_research_worker as review


def proposed_layer(contract, path, **kwargs):
    return review.proposed_layer(contract, path, family='csidh', **kwargs)


if __name__ == '__main__':
    review.main('csidh')
