import { LoaderCircle } from "lucide-react";

import { useGeneralParties, useGeneralPartyMutations } from "../../features/documents/server";
import PartyMasterForm from "./PartyMasterForm";
import { validatePhase2PartyDraft, type Phase2PartyDraft } from "../features/phase2/phase2Parties";
import { PrototypeBackendErrorBanner, PrototypeStateBanner } from "../components/PrototypeServerState";

type Props = {
  mode: "create" | "edit";
  partyId?: string;
  onBack: () => void;
  onServerSaved?: (partyId: string) => void;
};

export default function PartyForm({ mode, partyId, onBack, onServerSaved }: Props) {
  const server = useGeneralParties();
  const mutations = useGeneralPartyMutations();
  const existingServerParty = mode === "edit" ? server.parties.find((party) => party.id === partyId) : undefined;
  if ((!server.enabled || server.isPending)) {
    return <PrototypeStateBanner tone="neutral" busy icon={<LoaderCircle size={17} className="is-spinning" />} title="Loading Party master" description="Reading the current legal identity from the server." />;
  }

  if (server.error) {
    return <PrototypeBackendErrorBanner error={server.error} onRetry={() => { void server.refetch(); }} onBack={onBack} />;
  }

  if (mode === "edit" && !existingServerParty) {
    return <PrototypeStateBanner tone="warning" icon={<LoaderCircle size={17} />} title="Party not found" description="This party is no longer available in the active business." action={undefined} />;
  }

  const mutationError = mutations.save.error ?? mutations.archive.error;
  const handleSave = (draft: Phase2PartyDraft) => {
    validatePhase2PartyDraft(server.phase2Parties, draft, existingServerParty?.id);
    mutations.save.mutate(
      { draft, existing: existingServerParty },
      { onSuccess: (party) => onServerSaved?.(party.id) },
    );
  };
  const handleArchive = (id: string) => {
    const existing = server.parties.find((party) => party.id === id);
    if (!existing) return;
    mutations.archive.mutate(existing, { onSuccess: (party) => onServerSaved?.(party.id) });
  };

  return (
    <>
      {mutationError ? <PrototypeBackendErrorBanner error={mutationError} /> : null}
      {(mutations.save.isPending || mutations.archive.isPending)
        ? <PrototypeStateBanner tone="neutral" busy icon={<LoaderCircle size={17} className="is-spinning" />} title="Saving Party master" description="The current business directory is being updated on the server." />
        : null}
      <PartyMasterForm
        key={`${mode}-${partyId || "new"}`}
        parties={server.phase2Parties}
        partyId={mode === "edit" ? partyId : undefined}
        initialRole="Customer"
        workspaceLabel="Business directory · Shared Party master"
        backLabel="Parties"
        onBack={onBack}
        onSave={handleSave}
        onArchive={handleArchive}
      />
    </>
  );
}
