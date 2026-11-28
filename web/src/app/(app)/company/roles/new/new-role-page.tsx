"use client";

import { useRouter } from "next/navigation";

import { NewRoleForm } from "@/components/company/roles-list";

export function NewRole() {
  const router = useRouter();
  return <NewRoleForm onCreated={(role) => router.push(`/company/roles/${role.id}`)} />;
}
