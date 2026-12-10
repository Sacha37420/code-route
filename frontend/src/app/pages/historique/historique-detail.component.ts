import { Component, OnInit, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { ApiService } from '../../core/api.service';
import { ProtectedImageComponent } from '../../core/protected-image.component';
import { QuizReponseDetail, QuizSessionDetail } from '../../core/models';

@Component({
  selector: 'app-historique-detail',
  standalone: true,
  imports: [RouterLink, DatePipe, ProtectedImageComponent],
  templateUrl: './historique-detail.component.html',
  styleUrl: './historique-detail.component.scss',
})
export class HistoriqueDetailComponent implements OnInit {
  private api = inject(ApiService);
  private route = inject(ActivatedRoute);

  session = signal<QuizSessionDetail | undefined>(undefined);
  loading = signal(true);
  erreur = signal('');

  ngOnInit(): void {
    const id = Number(this.route.snapshot.paramMap.get('id'));
    this.api.getSessionDetail(id).subscribe({
      next: session => {
        this.session.set(session);
        this.loading.set(false);
      },
      error: err => {
        this.erreur.set(err.status === 404 || err.status === 403
          ? "Ce quiz est introuvable dans votre historique."
          : "Le détail du quiz n'a pas pu être chargé. Rechargez la page dans un instant.");
        this.loading.set(false);
      },
    });
  }

  /** Même règle que le backend (`deja_repondue`) : une réponse enregistrée porte un choix ou un temps. */
  repondue(qr: QuizReponseDetail): boolean {
    return qr.reponses_choisies.length > 0 || qr.temps_ms !== null;
  }

  illustrationUrl(questionId: number): string {
    return this.api.questionIllustrationUrl(questionId);
  }
}
