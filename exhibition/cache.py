from django.db import transaction

from exhibition.services import delete_cached_fragment
from exhibition.models import Exhibitions, Portfolio


def invalidate_persons_cache(person_type: str, exhibition_slugs=None, include_index: bool = True):
    """Сбрасывает кэш списков персон (jury/exhibitors/partners/winners), выставок и главной после коммита транзакции."""
    slugs = list(exhibition_slugs) if exhibition_slugs is not None else None

    def _clear():
        target_slugs = slugs
        if target_slugs is None:
            target_slugs = list(Exhibitions.objects.values_list('slug', flat=True))

        for value in (None, '', 'all', *target_slugs):
            delete_cached_fragment('persons', person_type, value)

        for slug in target_slugs:
            delete_cached_fragment('exhibition_content', slug)

        if include_index:
            delete_cached_fragment('index_page')

    transaction.on_commit(_clear)


def invalidate_gallery_cache(exhibition_slug: str):
    """Сбрасывает кэш галереи выставки после коммита транзакции."""
    if not exhibition_slug:
        return

    def _clear():
        delete_cached_fragment('exhibition_gallery', exhibition_slug)
        delete_cached_fragment('exhibition_overlay', exhibition_slug)

    transaction.on_commit(_clear)


def invalidate_portfolio_cache(portfolio: "Portfolio"):
    owner = portfolio.owner
    owner_slug = owner.slug
    owner_id = owner.id
    project_id = portfolio.project_id
    category_slugs = list(
        portfolio.nominations.exclude(category__isnull=True).values_list('category__slug', flat=True)
    )

    from .models import Winners
    victory_pairs = list(
        Winners.objects.filter(portfolio=portfolio).values_list('exhibition__slug', 'nomination__slug')
    )

    def _clear():
        delete_cached_fragment('portfolio_list', owner_slug, project_id, True)
        delete_cached_fragment('portfolio_list', owner_slug, project_id, False)
        delete_cached_fragment('portfolio_slider', owner_slug, project_id)
        delete_cached_fragment('participant_detail', owner_id)

        for category_slug in category_slugs:
            delete_cached_fragment('projects_list', category_slug)
            delete_cached_fragment('sidebar', category_slug)

        for exh_slug, nom_slug in victory_pairs:
            if not exh_slug or not nom_slug:
                continue
            delete_cached_fragment('portfolio_list', exh_slug, nom_slug, True)
            delete_cached_fragment('portfolio_list', exh_slug, nom_slug, False)
            delete_cached_fragment('portfolio_slider', exh_slug, nom_slug)

    transaction.on_commit(_clear)
