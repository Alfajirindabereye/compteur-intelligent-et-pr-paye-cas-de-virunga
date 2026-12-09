"""Évalue l'assistant abonné sur 45 questions (dont des pièges) et affiche un score.

    manage.py eval_assistant                    # moteur local (fiches + outils, sans réseau)
    manage.py eval_assistant --moteur deepseek  # DeepSeek (clé DEEPSEEK_API_KEY dans .env)
    manage.py eval_assistant --details          # affiche aussi chaque réponse

Les données d'essai sont créées puis effacées (transaction annulée) : la base n'est pas modifiée.
Aucune notification n'est envoyée.
"""
from collections import Counter

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from energy import assistant_eval


class _Rollback(Exception):
    pass


def _engine(name: str):
    # Score « avant » (moteur de règles d'avant le lot D) : 28 / 45, mesuré avec ces mêmes questions sur le moteur du commit c21c8e1.
    from energy import assistant

    if name == "deepseek":
        if not settings.DEEPSEEK_API_KEY:
            raise CommandError("DEEPSEEK_API_KEY absente de backend/.env : utilisez le moteur local (par défaut).")
        return lambda meter, question: assistant.answer(meter, question, use_llm=True, record=False)["answer"]
    return lambda meter, question: assistant.answer(meter, question, use_llm=False, record=False)["answer"]


class Command(BaseCommand):
    help = "Évalue l'assistant abonné (45 questions, pièges compris) et affiche le score."

    def add_arguments(self, parser):
        parser.add_argument("--moteur", choices=["local", "deepseek"], default="local",
                            help="local : fiches + outils sans réseau ; deepseek : modèle en ligne.")
        parser.add_argument("--details", action="store_true", help="Afficher chaque question et sa réponse.")

    def handle(self, *args, **options):
        run = _engine(options["moteur"])
        results = []
        try:
            with transaction.atomic():
                meter = assistant_eval.build_fixture()
                facts = assistant_eval.facts_for(meter)
                for case in assistant_eval.CASES:
                    try:
                        answer = run(meter, case.question)
                    except Exception as exc:  # un moteur en panne compte comme un échec, sans arrêter l'évaluation
                        answer = ""
                        problems = [f"erreur : {type(exc).__name__}"]
                    else:
                        problems = assistant_eval.check(case, answer, facts)
                    results.append((case, answer, problems))
                raise _Rollback
        except _Rollback:
            pass

        passed = Counter()
        total = Counter()
        for case, answer, problems in results:
            total[case.category] += 1
            if not problems:
                passed[case.category] += 1
            if options["details"] or problems:
                mark = "OK " if not problems else "ÉCHEC"
                self.stdout.write(f"[{mark}] ({case.category}) {case.question}")
                if problems:
                    self.stdout.write(f"        -> {'; '.join(problems)}")
                if options["details"]:
                    preview = " ".join((answer or "").split())[:300]
                    self.stdout.write(f"        réponse : {preview}")
        self.stdout.write("")
        self.stdout.write(f"Moteur : {options['moteur']}")
        for category in total:
            self.stdout.write(f"  {category:<13} {passed[category]:>2} / {total[category]}")
        score = sum(passed.values())
        count = sum(total.values())
        self.stdout.write(self.style.SUCCESS(f"Score : {score} / {count} ({score * 100 // count} %)"))
