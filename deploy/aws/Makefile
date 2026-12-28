# L'ambiente AWS (ambiente B): V2 e V3 su EKS (#203). Da questa cartella.
#
# Dal computer, una volta per sessione:
#   make immagini               costruisce l'immagine del commit e la pubblica nel registro dell'account
#   make accendi CONFERMO=si    crea il cluster e ci mette tutto quello che serve. DA QUI SI PAGA: circa 0,57 USD l'ora
#   make prepara                solo la seconda parte (si può ripetere): controller, dischi, ALB, osservabilità
#   make spegni                 toglie tutto nell'ordine giusto, distrugge il cluster e controlla che non resti nulla
#   make registro-togli         cancella le immagini dal registro, a fine fase
#
# Per provare una cosa a mano:
#   make v2 | make v3           la versione da zero, come in deploy/k8s
#   make togli                  toglie la versione accesa, dati compresi; ALB e osservabilità restano
#
# Comandi, costi e differenze dal locale: README.md.

CLUSTER := kintsugi-prova
REGIONE := eu-north-1
LOCALE  := .locale
PYTHON  ?= python3
# I permessi del cluster stanno in un file a parte, che si aggiunge a quello di sempre (kubectl salta un file che non c'è).
export KUBECONFIG := $(CURDIR)/$(LOCALE)/kubeconfig:$(HOME)/.kube/config
CONTESTO ?= kintsugi-aws
KUBECTL := kubectl --context $(CONTESTO)
# IMMAGINE_APP: la scrive immagini.sh.
-include $(LOCALE)/immagini.env
export AWS_PAGER :=

# I manifest dicono `kintsugi:dev`, come in locale: qui si mette l'indirizzo vero, che non può stare nel repository.
METTI_IMMAGINI = sed -e 's|image: kintsugi:dev|image: $(IMMAGINE_APP)|'
NASCONDI = sed -E 's/[0-9]{12}/<account>/g'

immagini:
	./immagini.sh

accendi: immagini-pronte
	@test "$(CONFERMO)" = si || { echo "Accende 4 macchine, EKS e un ALB: circa 0,57 USD l'ora finché non si lancia make spegni."; \
		echo "Per partire: make accendi CONFERMO=si"; exit 1; }
	TIENI_IMMAGINI=si ./pulizia.sh
	eksctl create cluster -f cluster.yaml --write-kubeconfig=false
	@$(MAKE) --no-print-directory prepara

kubeconfig:
	@mkdir -p $(LOCALE)
	@aws eks update-kubeconfig --region $(REGIONE) --name $(CLUSTER) --alias kintsugi-aws --kubeconfig $(LOCALE)/kubeconfig | $(NASCONDI)

# Il controller dell'ALB si installa solo a cluster finito: i suoi permessi sono l'ultima cosa che eksctl crea.
VERSIONE_CONTROLLER := 3.8.0
controller: kubeconfig
	@VPC=$$(aws eks describe-cluster --region $(REGIONE) --name $(CLUSTER) --query cluster.resourcesVpcConfig.vpcId --output text) && \
	helm upgrade --install aws-load-balancer-controller aws-load-balancer-controller \
		--kube-context $(CONTESTO) \
		--repo https://aws.github.io/eks-charts --version $(VERSIONE_CONTROLLER) --namespace kube-system \
		--set clusterName=$(CLUSTER) --set region=$(REGIONE) --set vpcId="$$VPC" \
		--set serviceAccount.name=aws-load-balancer-controller --set defaultTags.progetto=kintsugi >/dev/null
	$(KUBECTL) -n kube-system rollout status deployment/aws-load-balancer-controller --timeout=300s

prepara: immagini-pronte
	@$(MAKE) --no-print-directory controller
	@$(MAKE) --no-print-directory componenti
	$(KUBECTL) apply -k k8s/fisso
	$(KUBECTL) wait ingress/api --for=jsonpath='{.status.loadBalancer.ingress[0].hostname}' --timeout=300s
	aws elbv2 wait load-balancer-available --region $(REGIONE) --names kintsugi
	@echo "ambiente pronto: ALB attivo. Le versioni: make v2, make v3"

# Quello che non dipende da AWS: si prova anche su kind (CONTESTO=kind-…). L'etichetta sul namespace accende il pod
# readiness gate: un pod dell'API è pronto solo quando anche l'ALB lo considera pronto.
componenti: immagini-pronte
	$(PYTHON) ../k8s/parametri.py >/dev/null
	$(KUBECTL) label namespace default elbv2.k8s.aws/pod-readiness-gate-inject=enabled --overwrite
	$(KUBECTL) apply -k ../k8s/osservabilita >/dev/null
	$(KUBECTL) -n osservabilita wait --for=condition=Available deployment --all --timeout=300s

immagini-pronte:
	@test -n "$(IMMAGINE_APP)" || { echo "errore: mancano le immagini: make immagini"; exit 1; }
	@case "$(CONTESTO)" in kind-*) ;; *) case "$(IMMAGINE_APP)" in \
		*:$$(git rev-parse HEAD)@sha256:*) ;; \
		*) echo "errore: le immagini non sono del commit $$(git rev-parse HEAD): make immagini"; exit 1;; esac;; esac

# Una versione da zero, con gli stessi passi e le stesse attese di deploy/k8s/Makefile.
ATTESA_VERSIONE := 180s
ETICHETTA := app.kubernetes.io/part-of=kintsugi
v2 v3: immagini-pronte
	$(PYTHON) ../k8s/parametri.py >/dev/null
	$(KUBECTL) kustomize k8s/$@ >/dev/null
	@$(MAKE) --no-print-directory togli
	$(KUBECTL) kustomize k8s/$@ | $(METTI_IMMAGINI) | $(KUBECTL) apply -f -
	$(KUBECTL) wait --for=condition=Available deployment -l $(ETICHETTA) --timeout=$(ATTESA_VERSIONE) \
		|| { echo "errore: $@ non è pronta in $(ATTESA_VERSIONE)"; \
			$(KUBECTL) get pods -o wide; \
			$(KUBECTL) get events --field-selector type=Warning; exit 1; }
	$(KUBECTL) get pods -o wide -L kintsugi/versione
	@echo "$@ pronta"

# I tipi di V2 e V3, scritti per esteso.
togli:
	$(KUBECTL) delete deployment,replicaset,pod,service,pvc,configmap -l $(ETICHETTA) --ignore-not-found --wait

# L'ordine conta: ALB e dischi li crea Kubernetes, non eksctl. Se il cluster sparisse prima, resterebbero accesi.
spegni: kubeconfig
	@$(MAKE) --no-print-directory togli
	$(KUBECTL) delete -f k8s/fisso/ingresso.yaml --ignore-not-found --wait --timeout=300s
	$(KUBECTL) delete pvc --all --all-namespaces --wait --timeout=180s
	@if [ -n "$$($(KUBECTL) get pv -o name)" ]; then $(KUBECTL) wait --for=delete pv --all --timeout=180s; fi
	eksctl delete cluster -f cluster.yaml --wait --disable-nodegroup-eviction
	TIENI_IMMAGINI=si ./pulizia.sh

registro-togli:
	-aws ecr delete-repository --region $(REGIONE) --repository-name kintsugi/app --force >/dev/null
	./pulizia.sh

.PHONY: immagini accendi kubeconfig controller prepara componenti immagini-pronte v2 v3 togli spegni registro-togli
