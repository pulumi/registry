import { Choosable } from "./choosable";

describe("pulumi-choosable", () => {
    it("builds", () => {
        expect(new Choosable()).toBeTruthy();
    });

    describe("initial language", () => {
        beforeEach(() => (document.documentElement.dataset.language = "python"));
        afterEach(() => delete document.documentElement.dataset.language);

        function load(props: Partial<Choosable>) {
            const choosable = Object.assign(new Choosable(), props);
            choosable.componentWillLoad();
            return choosable.selection;
        }

        it("is the language set on <html>", () => {
            expect(load({ type: "language" })).toBe("python");
        });

        it("keeps a selection that a chooser applied", () => {
            expect(load({ type: "language", selection: "go" })).toBe("go");
        });

        it("does not apply to other types", () => {
            expect(load({ type: "os" })).toBeUndefined();
        });
    });
});
