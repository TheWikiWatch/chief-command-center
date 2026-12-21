import { render } from "@testing-library/react";
import { Streamdown } from "streamdown";
import { expect, it } from "vitest";

it("draws the HTML a message may carry, and never its scripts", async () => {
  const view = render(<Streamdown>{"A <b>bold</b> word.\n\n<details open><summary>More</summary>Inside</details>\n\n<script>window.bad = 1</script>\n\nThe end."}</Streamdown>);
  await view.findByText(/The end/);
  expect(view.container.querySelector("b")?.textContent).toBe("bold");
  expect(view.container.querySelector("details summary")?.textContent).toBe("More");
  expect(view.container.querySelector("script")).toBeNull();
});

it("survives broken halves of emoji inside HTML (parse5 before 8.1.1 threw on them)", async () => {
  const view = render(<Streamdown>{"Start <b>\ude00\ude00\ude00</b> 😀 still here."}</Streamdown>);
  await view.findByText(/still here/);
  expect(view.container.textContent).toContain("😀 still here.");
});
