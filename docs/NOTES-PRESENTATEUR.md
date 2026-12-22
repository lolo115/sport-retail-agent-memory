# Notes du présentateur (Coach Sport, Free Edition)

Notes destinées à la personne qui présente la démo ; les guides d'installation pour les utilisateurs sont
[README.fr.md](../README.fr.md) et [README.en.md](../README.en.md).

## Déroulé conseillé (talk track)

1. **Le décor** (onglet Architecture) : deux mémoires, court terme (checkpoints) et long terme (store + pgvector), dans
   le même projet Lakebase que le catalogue.
2. **Session 1** : Inès se présente ; dans l'inspecteur, les INSERT dans les checkpoints puis dans `store` /
   `store_vectors` quand l'agent appelle `remember`.
3. **Outils métier** : le stock du magasin de Lyon, une jointure SQL dans la même base que la mémoire.
4. **Distiller la session** : la distillation « à froid », notre propre code.
5. **Nouvelle session** : l'agent se souvient de la pointure sans la redemander (rappel pgvector).
6. **Explorateur** : la mémoire est une table, on la requête et on la joint.
7. **Droit à l'oubli** : `forget` sur un fait, puis l'effacement complet en une transaction.
8. **Ce que Lakebase apporte** : branches, PITR, rôles Postgres, mise en veille, et les limites Free Edition.

Avant la démo : `./deploy.sh start` (l'App s'arrête au bout de 24 h), puis un premier message « à blanc » (le compute
Lakebase et le modèle sont plus lents au premier appel). Inès doit être vierge : bouton d'effacement de l'onglet
Sécurité & RGPD, ou `./deploy.sh test` qui se termine par son effacement.

## Choix des modèles (mesuré le 22/12/2026 sur Free Edition)

Premier tour d'Inès, deux essais par modèle (l'agent doit appeler `remember` et `search_products`, sans inventer de SKU) :

| Modèle | Résultat |
|---|---|
| `databricks-qwen35-122b-a10b` | réussi 2 fois sur 2, 5 à 7 s, aucun produit inventé : **modèle de l'agent** |
| `databricks-gpt-oss-120b` | réussi, mais 70 à 130 s par tour |
| `databricks-qwen3-next-80b-a3b-instruct` | saute des appels d'outils et invente des produits (marques réelles, SKU faux) : écarté pour l'agent |
| `databricks-llama-4-maverick`, `databricks-meta-llama-3-3-70b-instruct` | endpoints dépréciés |

Qwen3.5 raisonne avant de répondre, sans moyen de le désactiver sur cet endpoint (`reasoning_effort` est accepté mais
sans effet) : sur une distillation, il épuisait son budget de jetons sans rendre de JSON. La distillation utilise donc
Qwen3-Next 80B (extraction en JSON, sans outil, environ 1 s, résultat stable sur 3 essais).

## Vérifications faites

- Test de bout en bout (`scripts/test_deployed.py`, 14 contrôles) : 14 / 14 en local sur la base et les modèles
  Free Edition.
- Installation rejouée depuis une copie vierge du paquet : `check`, `create-project`, `setup`, `deploy` réussis ;
  App en état RUNNING (le démarrage ouvre le pool Lakebase avec le service principal de l'App).
- Le test sur l'URL déployée demande un profil CLI OAuth (`databricks auth login`) : le proxy des Apps refuse les
  jetons d'accès personnels.
