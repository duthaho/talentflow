// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Footer } from "./Footer";

describe("Footer", () => {
  it("links the Apache-2.0 claim to the repository and its LICENSE", () => {
    render(<Footer />);
    expect(screen.getByText("TalentFlow is open source under the Apache License 2.0.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Apache License 2.0" })).toHaveAttribute("href", "https://github.com/duthaho/talentflow/blob/main/LICENSE");
    expect(screen.getByRole("link", { name: "Source on GitHub" })).toHaveAttribute("href", "https://github.com/duthaho/talentflow");
  });
});
