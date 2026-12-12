import { Component, OnInit, inject, signal } from '@angular/core';
import { HttpErrorResponse } from '@angular/common/http';
import { FormsModule } from '@angular/forms';
import { ApiService } from '../../core/api.service';
import { ProtectedImageComponent } from '../../core/protected-image.component';
import {
  Difficulte, IllustrationDisponible, QuestionAdmin, ReponseAdmin, StatutQuestion, Theme, TypeQuestion,
} from '../../core/models';

interface FormulaireQuestion {
  id?: number;
  /** Statut d'une question existante, conservé à l'enregistrement. */
  statut?: StatutQuestion;
  theme: number | null;
  enonce: string;
  type: TypeQuestion;
  difficulte: Difficulte;
  explication_generale: string;
  illustration_credit: string;
  illustration_path: string;
  reponses: ReponseAdmin[];
}

function formulaireVide(): FormulaireQuestion {
  return {
    theme: null, enonce: '', type: 'qcm_unique', difficulte: 'facile',
    explication_generale: '', illustration_credit: '', illustration_path: '',
    reponses: [
      { texte: '', correcte: true, explication: '' },
      { texte: '', correcte: false, explication: '' },
    ],
  };
}

@Component({
  selector: 'app-questions-admin',
  standalone: true,
  imports: [FormsModule, ProtectedImageComponent],
  templateUrl: './questions-admin.component.html',
  styleUrl: './questions-admin.component.scss',
})
export class QuestionsAdminComponent implements OnInit {
  private api = inject(ApiService);

  themes = signal<Theme[]>([]);
  questions = signal<QuestionAdmin[]>([]);
  loading = signal(true);

  filtreTheme = '';
  filtreStatut = '';

  editing = signal(false);
  form: FormulaireQuestion = formulaireVide();
  fichierChoisi: File | null = null;
  banque = signal<IllustrationDisponible[]>([]);
  showBanque = signal(false);
  /** Erreur d'enregistrement, affichée sous le formulaire. */
  erreur = signal('');
  /** Enregistrement en cours : empêche un second envoi (double clic). */
  envoi = signal(false);

  ngOnInit(): void {
    this.api.getThemes().subscribe(themes => this.themes.set(themes));
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.api.getQuestions({
      theme: this.filtreTheme ? Number(this.filtreTheme) : undefined,
      statut: this.filtreStatut || undefined,
    }).subscribe(questions => {
      this.questions.set(questions);
      this.loading.set(false);
    });
  }

  illustrationUrl(id: number): string {
    return this.api.questionIllustrationUrl(id);
  }

  startCreate(): void {
    this.form = formulaireVide();
    this.fichierChoisi = null;
    this.editing.set(true);
  }

  startEdit(q: QuestionAdmin): void {
    this.form = {
      id: q.id, statut: q.statut, theme: q.theme, enonce: q.enonce, type: q.type, difficulte: q.difficulte,
      explication_generale: q.explication_generale, illustration_credit: q.illustration_credit,
      illustration_path: q.illustration_path,
      reponses: q.reponses.map(r => ({ ...r })),
    };
    this.fichierChoisi = null;
    this.editing.set(true);
  }

  cancelEdit(): void {
    this.erreur.set('');
    this.editing.set(false);
    this.showBanque.set(false);
  }

  onTypeChange(): void {
    if (this.form.type === 'vrai_faux') {
      this.form.reponses = [
        { texte: 'Vrai', correcte: true, explication: '' },
        { texte: 'Faux', correcte: false, explication: '' },
      ];
    }
  }

  ajouterReponse(): void {
    this.form.reponses.push({ texte: '', correcte: false, explication: '' });
  }

  supprimerReponse(index: number): void {
    if (this.form.reponses.length <= 2) return;
    this.form.reponses.splice(index, 1);
  }

  choisirCorrecteUnique(index: number): void {
    this.form.reponses.forEach((r, i) => { r.correcte = i === index; });
  }

  onFichierChange(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.fichierChoisi = input.files?.[0] ?? null;
  }

  toggleBanque(): void {
    this.showBanque.update(v => !v);
    if (this.showBanque() && this.banque().length === 0) {
      this.api.getIllustrationsDisponibles().subscribe(items => this.banque.set(items));
    }
  }

  choisirDansBanque(item: IllustrationDisponible): void {
    this.form.illustration_path = item.relative_path;
    this.form.illustration_credit = item.credit;
    this.showBanque.set(false);
  }

  submit(): void {
    if (this.envoi()) return;
    this.erreur.set('');
    if (!this.form.theme || !this.form.enonce.trim()) {
      this.erreur.set("Choisissez un thème et saisissez l'énoncé.");
      return;
    }
    const nbBonnes = this.form.reponses.filter(r => r.correcte).length;
    if (nbBonnes === 0) {
      this.erreur.set('Au moins une réponse doit être marquée correcte.');
      return;
    }
    if (this.form.type !== 'qcm_multiple' && nbBonnes > 1) {
      this.erreur.set('Une question à réponse unique a une seule bonne réponse.');
      return;
    }

    // Envoi JSON (pas FormData) : QuestionAdminSerializer a un champ imbriqué
    // `reponses` (liste d'objets) — le parseur multipart de DRF ne sait pas
    // reconstruire une liste imbriquée à partir d'un champ FormData, seul le
    // JSONParser le fait correctement. Le fichier, lui, part dans une requête
    // multipart séparée juste après (uniquement s'il a changé).
    const payload = {
      theme: this.form.theme,
      enonce: this.form.enonce,
      type: this.form.type,
      difficulte: this.form.difficulte,
      explication_generale: this.form.explication_generale,
      illustration_credit: this.form.illustration_credit,
      illustration_path: this.form.illustration_path,
      // Création : validée d'emblée (saisie humaine). Modification : le statut
      // ne change pas — une question rejetée ne revient pas dans les quiz,
      // une proposition IA se valide par son bouton « Valider ».
      statut: this.form.statut ?? 'validee',
      reponses: this.form.reponses,
    };

    const obs = this.form.id
      ? this.api.updateQuestion(this.form.id, payload)
      : this.api.createQuestion(payload);

    const terminer = () => {
      this.envoi.set(false);
      this.cancelEdit();
      this.load();
    };
    const echec = (err: HttpErrorResponse) => {
      this.envoi.set(false);
      this.erreur.set(this.messageErreur(err));
    };

    this.envoi.set(true);
    obs.subscribe({
      next: saved => {
        // Enregistrée : une nouvelle question se modifie désormais (pas de doublon
        // si l'envoi de l'illustration échoue puis qu'on réessaie).
        this.form.id = saved.id;
        this.form.statut = saved.statut;
        if (this.fichierChoisi) {
          const fd = new FormData();
          fd.set('illustration_file', this.fichierChoisi);
          this.api.updateQuestion(saved.id, fd).subscribe({
            next: terminer,
            error: () => {
              this.envoi.set(false);
              this.erreur.set("La question est enregistrée, mais pas l'illustration. Réessayez l'envoi de l'image.");
            },
          });
        } else {
          terminer();
        }
      },
      error: echec,
    });
  }

  /** Message lisible tiré d'un refus de l'API (jamais le corps brut). */
  private messageErreur(err: HttpErrorResponse): string {
    const premier = (v: unknown): string =>
      typeof v === 'string' ? v : Array.isArray(v) && typeof v[0] === 'string' ? v[0] : '';
    const corps = err.error;
    const message = corps && typeof corps === 'object'
      ? premier(corps.detail) || premier(corps.reponses) || premier(corps.non_field_errors)
      : '';
    return message || "La question n'a pas pu être enregistrée. Vérifiez les champs et réessayez.";
  }

  valider(q: QuestionAdmin): void {
    this.erreur.set('');
    this.api.validerQuestion(q.id).subscribe({
      next: () => this.load(),
      error: () => this.erreur.set("La question n'a pas pu être validée. Réessayez."),
    });
  }

  rejeter(q: QuestionAdmin): void {
    this.erreur.set('');
    this.api.rejeterQuestion(q.id).subscribe({
      next: () => this.load(),
      error: () => this.erreur.set("La question n'a pas pu être rejetée. Réessayez."),
    });
  }

  supprimer(q: QuestionAdmin): void {
    if (!confirm('Supprimer cette question ? Elle disparaîtra aussi de la correction des quiz déjà joués.')) return;
    this.erreur.set('');
    this.api.deleteQuestion(q.id).subscribe({
      next: () => this.load(),
      error: () => this.erreur.set("La question n'a pas pu être supprimée. Réessayez."),
    });
  }

  statutLabel(s: StatutQuestion): string {
    return { validee: 'Validée', proposee: 'Proposée (IA)', rejetee: 'Rejetée' }[s];
  }
}
