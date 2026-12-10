from django import forms
from django.utils.translation import gettext_lazy as _l


class RatingForm(forms.Form):
    SCORE_CHOICES = [
        (1, _l("1 étoile")),
        (2, _l("2 étoiles")),
        (3, _l("3 étoiles")),
        (4, _l("4 étoiles")),
        (5, _l("5 étoiles")),
    ]

    score = forms.TypedChoiceField(
        label=_l("Votre note"),
        choices=SCORE_CHOICES,
        coerce=int,
        error_messages={"required": _l("Choisissez une note entre 1 et 5 étoiles.")},
    )
    comment = forms.CharField(
        label=_l("Commentaire"),
        max_length=400,
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
